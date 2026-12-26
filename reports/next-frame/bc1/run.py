"""Offline Vulkan differential and RDNA cross-compilation, no physical GPU needed."""
import argparse
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAYOUTS = ("stock", "interleaved", "split", "swar")


def prepare(work, release=False):
    artifacts = sp.check_output(
        ["cargo", "build", "--locked", "-p", "jaxe-formats", "--message-format=json"]
        + (["--release", "--config", "profile.release.lto=false"] if release else []),
        cwd=ROOT, text=True,
    )
    libs = [Path(f) for msg in map(json.loads, artifacts.splitlines())
            if msg.get("target", {}).get("name") == "fast_bcpack"
            for f in msg["filenames"] if f.endswith(".rlib")]
    lib, = libs
    src = work / "src"
    shutil.copytree(ROOT / "crates/jaxe-formats/src", src)
    return src, lib


def fixtures(work):
    src, lib = prepare(work)
    with (src / "bcpack.rs").open("a") as out:
        out.write("\n" + (HERE / "fixture.rs").read_text())
    (src / "main.rs").write_text("mod bcpack; fn main() { bcpack::write_fixtures(); }")
    sp.run(["rustc", "--edition=2024", "-O", "-Adead_code", "src/main.rs", "-o", "fixture",
            "--extern", f"fast_bcpack={lib}", "-L", f"dependency={lib.parent}"], cwd=work, check=True)
    sp.run(["./fixture"], cwd=work, check=True)
    for n in (1024, 32768, 32769, 262144):
        yield (work / f"input-{n}").read_bytes(), (work / f"expected-{n}").read_bytes()


def edge(n):
    """Independent forward recurrence. Each index is a separate mod-4 digit."""
    rng = random.Random(n)
    data, result = bytearray(), bytearray()
    colors, indices = [], []
    for i in range(256 + n):
        a, b = rng.getrandbits(24), rng.getrandbits(24)
        ix = rng.getrandbits(32)
        # 63 edges plus the leaf. The two histories cross different boundaries.
        d = 0 if i < 256 or i % 64 == 63 else 255 if i == 256 else 1
        e = 0 if i < 256 or i % 64 == 0 else 255 if i == 257 else 1
        data.extend(struct.pack("<4I", a, b, ix, d | e << 8))
        channels = [(v >> shift) & 255 for v in (a, b) for shift in (0, 8, 16)]
        digits = [(ix >> shift) & 3 for shift in range(0, 32, 2)]
        if d:
            channels = [x + y for x, y in zip(channels, colors[i - d])]
        if e:
            digits = [(x + y) % 4 for x, y in zip(digits, indices[i - e])]
        colors.append(channels)
        indices.append(digits)
        if i >= 256:
            for j in (0, 3):
                r, g, b = channels[j:j + 3]
                result.extend(struct.pack("<H", (r % 32) * 2048 + (g % 64) * 32 + b % 32))
            code = sum((0, 2, 3, 1)[x] << (2 * j) for j, x in enumerate(digits))
            result.extend(struct.pack("<I", code))
    return bytes(data), bytes(result)


def carries():
    """Mirror the additional 65-block D3D12 test on the CPU Vulkan driver."""
    rows = bytearray(257 * 16)
    expected = bytearray(8)
    for n in range(1, 65):
        rows.extend(struct.pack("<4I", 0xffffff, 0x010101, 0, int(n != 1)))
        for v in (-n, n):
            expected.extend(struct.pack("<H", (v % 32) * 2049 + (v % 64) * 32))
        expected.extend(bytes(4))
    return rows, expected


def compact(raw):
    def endpoint(v):
        return ((v & 31) << 11) | (((v >> 8) & 63) << 5) | ((v >> 16) & 31)

    interleaved, split, distances = bytearray(), bytearray(), bytearray()
    for a, b, ix, links in struct.iter_unpack("<4I", raw):
        if links > 0xffff:
            raise ValueError("unexpected link encoding")
        pair = endpoint(a) | (endpoint(b) << 16)
        interleaved.extend(struct.pack("<3I", pair, links, ix))
        split.extend(struct.pack("<2I", pair, ix))
        distances.extend(struct.pack("<H", links))
    split.extend(distances)
    if len(split) % 4:
        split.extend(b"\0\0")
    return raw, interleaved, split


def driver(icds, name, **overrides):
    path = (icds / f"{name}_icd.json").resolve(strict=True)
    env = dict(os.environ, VK_DRIVER_FILES=str(path), VK_ICD_FILENAMES=str(path))
    for key in ("RADV_DEBUG", "RADV_FORCE_FAMILY", "VK_ADD_DRIVER_FILES"):
        env.pop(key, None)
    return dict(env, **overrides)


def build(work, icds, output, engine):
    if engine:
        source = engine / "crates/jaxe-gpu/src/gpu_decode"
        shutil.copyfile(source / "compact.rs", work / "compact.rs")
        shutil.copyfile(HERE / "writer.rs", work / "writer.rs")
        sp.run(["rustc", "--edition=2024", "-O", "writer.rs"], cwd=work, check=True)
        rs = source.with_suffix(".rs").read_text()
        shader = rs.split('const SHADER: &str = r#"', 1)[1].split('"#;', 1)[0]
        if "#ifdef COMPACT" not in shader:
            raise ValueError("unexpected engine revision")
        (work / "default.hlsl").write_text(shader)
        (work / "engine.hlsl").write_text("#define COMPACT 1\n" + shader)

    sp.run(["g++", "-std=c++17", "-O2", str(HERE / "probe.cpp"),
            "-l:libvulkan.so.1", "-o", "probe"], cwd=work, check=True)
    rs = (ROOT / "crates/jaxe-gpu/src/gpu_decode.rs").read_text()
    hlsl = rs.split('const SHADER: &str = r#"', 1)[1].split('"#;', 1)[0]
    (work / "stock.hlsl").write_text(hlsl)
    for layout in LAYOUTS + (("default", "engine") if engine else ()):
        args = ["dxc", "-T", "cs_6_6", "-E", "main", "-HV", "2021", "-O3",
                str(HERE / "packed.hlsl") if layout in ("interleaved", "split", "swar") else layout + ".hlsl"]
        if layout in ("split", "swar"):
            args += ["-D", layout.upper() + "=1"]
        dxil, spirv = layout + ".dxil", layout + ".spv"
        sp.run(args + ["-Fo", dxil], cwd=work, check=True)
        sp.run(["dxv", dxil], cwd=work, check=True)
        sp.run(args + ["-spirv", "-fspv-target-env=vulkan1.2", "-fvk-t-shift", "1", "0",
                       "-fvk-u-shift", "2", "0", "-Fo", spirv], cwd=work, check=True)
        sp.run(["spirv-val", "--target-env", "vulkan1.2", spirv], cwd=work, check=True)
        for family in ("navi21", "navi31", "gfx1201"):
            env = driver(icds, "radeon",
                       RADV_FORCE_FAMILY=family, RADV_DEBUG="shaders,shaderstats",
                       MESA_SHADER_CACHE_DISABLE="true")
            run = sp.run(["./probe", "compile", spirv], env=env, cwd=work,
                         capture_output=True, text=True, check=True)
            if output:
                (output / f"{family}-{layout}.txt").write_text(run.stdout + run.stderr)
            if family.upper() not in run.stdout or "s_endpgm" not in run.stderr:
                raise RuntimeError(run.stdout + run.stderr[-512:])
            stats = dict(re.findall(r"^([a-zA-Z ]+): (\d+)$", run.stderr.split("*** SHADER STATS ***")[1], re.M))
            keys = ("Code size", "Instructions", "VMEM", "VGPRs", "Spilled SGPRs",
                    "Spilled VGPRs", "Scratch size")
            print(layout, run.stdout.strip(), {k: int(stats[k]) for k in keys})


def compare(work, icds, engine):
    env = driver(icds, "lvp")
    layouts = LAYOUTS + (("default", "engine") if engine else ())
    pairs = [edge(n) for n in (1, 63, 64, 65, 257)]
    pairs.append(carries())
    pairs.extend(fixtures(work))
    for raw, expected in pairs:
        blocks = len(expected) // 8
        (work / "ref").write_bytes(expected)
        inputs = compact(raw)
        inputs += (inputs[1],)  # SWAR reuses the 12-byte layout.
        print(f"blocks={blocks} input bytes={list(map(len, inputs))} output={len(expected)}")
        if engine:
            mapped = sp.check_output(["./writer"], input=raw, cwd=work)
            if mapped != inputs[1]:
                raise RuntimeError(f"mapped writer mismatch for {blocks} blocks")
            inputs += (raw, mapped)
        for layout, data in zip(layouts, inputs, strict=True):
            (work / "data").write_bytes(data)
            cmd = ["./probe", "check", layout + ".spv", "data", "ref"]
            test = sp.run(cmd, env=env, cwd=work, stdout=sp.PIPE, text=True)
            if test.returncode:
                raise RuntimeError(f"{layout} failed for {blocks} blocks ({test.returncode})")
            if blocks == 63:
                wrong = bytearray(expected)
                wrong[-1] ^= 1
                (work / "ref").write_bytes(wrong)
                negative = sp.run(cmd, env=env, cwd=work, stdout=sp.PIPE)
                if negative.returncode != 2:
                    raise RuntimeError("negative control failed")
                (work / "ref").write_bytes(expected)
    print(test.stdout.strip(), f"passed {len(pairs) * len(layouts)} byte and guard checks, "
          f"{len(layouts)} intentional mismatches detected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--icds", type=Path, default=Path("/usr/share/vulkan/icd.d"))
    parser.add_argument("--engine", type=Path, help="trusted compact-upload draft checkout")
    parser.add_argument("--output", type=Path, help="new directory for the RADV logs")
    args = parser.parse_args()
    if args.output:
        args.output.mkdir()
    with tempfile.TemporaryDirectory() as temp:
        build(Path(temp), args.icds.resolve(), args.output, args.engine)
        compare(Path(temp), args.icds.resolve(), args.engine)
