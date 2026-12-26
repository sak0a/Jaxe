"""Run a closed BC1 decode, optional CPU materialization and Vulkan texture consumer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"source boundary changed: {old}")
    return text.replace(old, new)


def fixture(work):
    data = sp.check_output(
        ["cargo", "build", "--locked", "-p", "jaxe-formats", "--message-format=json"],
        cwd=ROOT, text=True)
    lib, = [Path(path) for msg in map(json.loads, data.splitlines())
            if msg.get("target", {}).get("name") == "fast_bcpack"
            for path in msg["filenames"] if path.endswith(".rlib")]
    src = work / "src"
    shutil.copytree(ROOT / "crates/jaxe-formats/src", src)
    mod = src / "bcpack.rs"
    # Expose only test helpers in a private copy. No changes to the decoding code.
    s = once(mod.read_text(), "    fast: Option<Box<fast_bcpack::Tables>>",
             "    pub(crate) fast: Option<Box<fast_bcpack::Tables>>")
    mod.write_text(once(s, "fn decode_reference(", "pub(crate) fn decode_reference("))
    shutil.copyfile(HERE / "fixture.rs", src / "main.rs")
    sp.run(["rustc", "--edition=2024", "-O", "-Adead_code", "src/main.rs", "-o", "fixture",
            "--extern", f"fast_bcpack={lib}", "-L", f"dependency={lib.parent}"], cwd=work, check=True)
    sp.run(["./fixture"], cwd=work, check=True)
    modes = [row.split()[2] for row in (work / "cases").read_text().splitlines()]
    if modes != ["0", "1", "2", "5", "6", "9", "10"]:
        raise RuntimeError("unexpected texture layouts")
    for suffix in ("records", "raw"):
        if len({hashlib.sha256((work / f"{m}.{suffix}").read_bytes()).digest() for m in modes}) != 7:
            raise RuntimeError(f"duplicate {suffix} stream")


def shaders(work):
    source = (ROOT / "crates/jaxe-gpu/src/gpu_decode.rs").read_text()
    stock = source.split('const SHADER: &str = r#"', 1)[1].split('"#;', 1)[0]
    fused = once(stock, "uint count;", "uint count; uint widthBlocks; uint mode;")
    fused = once(fused, "[numthreads", (HERE / "address.hlsl").read_text() + "\n[numthreads")
    fused = once(fused, "dst.Store2(id.x*8,", "dst.Store2(linearBlock(id.x, mode, widthBlocks)*8,")
    special = """[[vk::constant_id(0)]] const uint selectedWidth = 256;
[[vk::constant_id(1)]] const uint selectedMode = 0;
""" + once(fused, "id.x, mode, widthBlocks", "id.x, selectedMode, selectedWidth")
    # BC1 image is viewed as RG32_UINT for one whole-block store per invocation.
    direct = once(special, "RWByteAddressBuffer dst", "RWTexture2D<uint2> dst")
    direct = once(direct, "dst.Store2(linearBlock(id.x, selectedMode, selectedWidth)*8,", """
    uint at = linearBlock(id.x, selectedMode, selectedWidth);
    dst[uint2(at % selectedWidth, at / selectedWidth)] = (""")
    # Alternative source when Jaxe's CPU decoder has already produced the BC1 bytes.
    blocks = direct[:direct.index("    uint i=id.x+256;")] + """
    uint at = linearBlock(id.x, selectedMode, selectedWidth);
    dst[uint2(at % selectedWidth, at / selectedWidth)] = src.Load2(id.x * 8);
}
"""
    for name, shader in [("stock", stock), ("resident", fused), ("special", special),
                         ("sample", (HERE / "sample.hlsl").read_text()),
                         ("direct", direct), ("blocks", blocks)]:
        (work / f"{name}.hlsl").write_text(shader)
        cmd = ["dxc", "-O3", "-T", "cs_6_6", "-E", "main", "-HV", "2021", name + ".hlsl"]
        if name in ("stock", "resident", "sample"):
            sp.run(cmd + ["-Fo", name + ".dxil"], cwd=work, check=True)
            sp.run(["dxv", name + ".dxil"], cwd=work, check=True)
        sp.run(cmd + ["-spirv", "-fspv-target-env=vulkan1.2", "-fvk-t-shift", "1", "0",
                      "-fvk-u-shift", "2", "0", "-Fo", name + ".spv"], cwd=work, check=True)
        sp.run(["spirv-val", "--target-env", "vulkan1.2", name + ".spv"], cwd=work, check=True)


def fixed_dxil(work):
    # DXIL has no Vulkan specialization constants. Bake the same seven pairs
    # and inspect the actual resource operation. No D3D12 device is used.
    checked = 0
    for name in ("special", "direct", "blocks"):
        hlsl = (work / f"{name}.hlsl").read_text()
        for row in (work / "cases").read_text().splitlines():
            width, _, mode = map(int, row.split())
            baked = once(hlsl, "[[vk::constant_id(0)]] const uint selectedWidth = 256;",
                         f"static const uint selectedWidth = {width};")
            baked = once(baked, "[[vk::constant_id(1)]] const uint selectedMode = 0;",
                         f"static const uint selectedMode = {mode};")
            stem = f"{name}-{mode}"
            (work / f"{stem}.hlsl").write_text(baked)
            sp.run(["dxc", "-O3", "-T", "cs_6_6", "-E", "main", "-HV", "2021",
                    stem + ".hlsl", "-Fo", stem + ".dxil"], cwd=work, check=True)
            sp.run(["dxv", stem + ".dxil"], cwd=work, check=True, stdout=sp.PIPE)
            text = sp.check_output(["dxc", "-dumpbin", stem + ".dxil"], cwd=work, text=True)
            op = "rawBufferStore" if name == "special" else "textureStore"
            if text.count(f"call void @dx.op.{op}.i32(") != 1:
                raise RuntimeError(f"unexpected {op} in {stem}")
            checked += 1
    print("baked DXIL variants validated and store instructions inspected", checked)


def icd(path, name, **options):
    driver = str((path / (name + "_icd.json")).resolve(strict=True))
    env = dict(os.environ, VK_DRIVER_FILES=driver, VK_ICD_FILENAMES=driver,
               MESA_SHADER_CACHE_DISABLE="true")
    for k in ("VALIDATE", "REPLAY_GUEST", "DIRECT_IMAGE", "RADV_DEBUG", "RADV_FORCE_FAMILY",
              "VK_INSTANCE_LAYERS", "VK_ADD_DRIVER_FILES"):
        env.pop(k, None)
    return dict(env, **options)


def generate_traces(work):
    sp.run(["rustc", "--edition=2024", "-O", HERE.parent / "ownership/main.rs", "-o", "plan"],
           cwd=work, check=True)
    for line in (work / "cases").read_text().splitlines():
        w, h, mode = map(int, line.split())
        data = sp.check_output(["./plan", "--bc1", str(w * h * 8)], cwd=work)
        (work / f"{mode}.plan").write_bytes(data)


def compile_only(work, path, direct=True):
    for gpu in ("navi21", "navi31", "gfx1201"):
        env = icd(path, "radeon", RADV_DEBUG="shaders,shaderstats", RADV_FORCE_FAMILY=gpu)
        if direct:
            env["DIRECT_IMAGE"] = "1"
        r = sp.run(["./chain", "compile"], cwd=work, env=env, text=True,
                   check=True, capture_output=True)
        (work / f"{gpu}.txt").write_text(r.stdout + r.stderr)
        if gpu.upper() not in r.stdout or r.stderr.count("s_endpgm") < 3:
            raise RuntimeError(f"unexpected RADV target or output for {gpu}")
        stats = r.stderr.split("*** SHADER STATS ***")[1:]
        names = ["stock", "resident", "sample"]
        modes = ["special", "direct", "blocks"] if direct else ["special"]
        for line in (work / "cases").read_text().splitlines():
            names.extend(prefix + "-" + line.split()[2] for prefix in modes)
        for name, section in zip(names, stats, strict=True):
            numbers = dict(re.findall(r"^([a-zA-Z ]+): (\d+)$", section, re.M))
            print(gpu, name, {k: int(numbers[k]) for k in
                  ("Code size", "Instructions", "VGPRs", "VMEM", "Spilled VGPRs", "Spilled SGPRs")})


def execute(work, path, validate, guest=False, direct=True):
    env = icd(path, "lvp")
    def check(mode, expected=0):
        proc = sp.run(["./chain", mode], cwd=work, env=env, text=True, capture_output=True)
        print(proc.stdout, end="")
        if proc.returncode != expected or proc.stderr or any(
                flag in proc.stdout for flag in ("VUID-", "SYNC-HAZARD", "Validation Error")):
            raise RuntimeError(f"{mode} exit={proc.returncode} {proc.stderr[:2000]}")
        return proc.stdout
    if validate:
        env["VALIDATE"] = "1"
        env["VK_KHRONOS_VALIDATION_SYNCVAL_SHADER_ACCESSES_HEURISTIC"] = "true"
        # Deliberately omit the dependency while recording. Do not submit.
        probes = ["missing-barrier"]
        if direct:
            probes.append("missing-image-barrier")
            env["DIRECT_IMAGE"] = "1"
        for mode in probes:
            probe = sp.run(["./chain", mode], cwd=work, env=env, text=True,
                           check=True, capture_output=True)
            log = probe.stdout + probe.stderr
            (work / f"{mode}.txt").write_text(log)
            if "SYNC-HAZARD-READ-AFTER-WRITE" not in log or "VUID-" in log:
                raise RuntimeError(f"sync validation failed for {mode}: {log[:500]}")
            print(f"detected {mode} (record only)")
    if guest:
        env["REPLAY_GUEST"] = "1"
    if direct:
        env["DIRECT_IMAGE"] = "1"
    result = check("replay")
    if result.count("direct image ") != (14 if direct else 0):
        raise RuntimeError("direct route count mismatch")
    env.pop("REPLAY_GUEST", None)
    env.pop("DIRECT_IMAGE", None)
    if result.count("guest wrap ") != (14 if guest else 0):
        raise RuntimeError("guest route count mismatch")
    if result.count(" backing=") != 70 or result.count("specialized layout=") != 14:
        raise RuntimeError("buffer replay count mismatch")
    if "all routes passed" not in result:
        raise RuntimeError("incomplete replay")
    for mode in ("bad-shape", "bad-generation", "bad-order", "bad-read", "bad-pixel"):
        if "detected " + mode not in check(mode, 2):
            raise RuntimeError(f"negative control escaped: {mode}")


def run(work, args):
    shaders(work)
    fixture(work)
    fixed_dxil(work)
    generate_traces(work)
    sp.run(["g++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
            HERE / "chain.cpp", "-l:libvulkan.so.1", "-o", "chain"], cwd=work, check=True)
    print("chain SHA256", hashlib.sha256((work / "chain").read_bytes()).hexdigest())
    if not args.cpu_only:
        compile_only(work, args.icds, not args.no_direct)
    if args.guest:
        # Exact synthetic wrap-32 module from the companion lowering probe.
        # Fail closed on any ABI, kernel, or toolchain byte change.
        module = args.guest.read_bytes()
        digest = hashlib.sha256(module).hexdigest()
        if digest != "afbbd36758c6c0e6cf485e166948b7f939755f9be2db8b384723a38ff10b2041":
            raise ValueError(f"unrecognized guest module {digest}")
        print("wrap-32 module SHA256", digest)
        (work / "guest.spv").write_bytes(module)
        sp.run(["spirv-val", "--target-env", "vulkan1.3", "guest.spv"], cwd=work, check=True)
    execute(work, args.icds, not args.no_validation, args.guest is not None, not args.no_direct)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--guest", type=Path, help="optional companion wrap-32/test.spv (pinned hash)")
    cli.add_argument("--out", type=Path, help="new directory for generated files and disassembly")
    cli.add_argument("--icds", type=Path, default=Path("/usr/share/vulkan/icd.d"))
    cli.add_argument("--cpu-only", action="store_true", help="skip RADV offline compilation")
    cli.add_argument("--no-direct", action="store_true", help="skip compatible storage image experiment")
    cli.add_argument("--no-validation", action="store_true", help="skip Khronos synchronization validation")
    args = cli.parse_args()
    if args.out:
        args.out.mkdir()
        run(args.out.resolve(), args)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), args)
