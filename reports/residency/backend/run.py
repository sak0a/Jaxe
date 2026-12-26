"""Lower bounded, synthetic GFX10 programs via Jaxe SSA, assemble SPIR-V and run on CPU Vulkan."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

import host
from fixtures import cases, carrier, encode, llvm_decode, reference, rejected, stream, words

HERE = Path(__file__).resolve().parent
TARGET = "vulkan1.3"
FAMILIES = ("navi21", "navi31", "gfx1201")


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Changed #18 probe at " + old)
    return text.replace(old, new)


def build(args, work):
    # Use the caller's Jaxe checkout and the pinned jaxe-shader library.
    msgs = sp.check_output(["cargo", "build", "--locked", "-p", "jaxe-shader", "--lib",
                            "--message-format=json"], cwd=args.engine, text=True)
    lib, = [Path(f) for item in map(json.loads, msgs.splitlines())
            if item.get("target", {}).get("name") == "jaxe_shader"
            for f in item.get("filenames", []) if f.endswith(".rlib")]
    sp.run(["rustc", "--edition=2024", str(HERE / "lower.rs"), "-o", "lower",
            "--extern", f"jaxe_shader={lib}", "-L", f"dependency={lib.parent}",
            "-L", f"dependency={lib.parent / 'deps'}"], cwd=work, check=True)

    # Share #18's validated Vulkan allocation and subgroup checks. No BC1 shader or DXC.
    sys.path.insert(0, str(args.kit / "native"))
    from waves import CAPS, STAGE
    probe = (args.kit / "bc1/probe.cpp").read_text()
    probe = once(probe, "VK_API_VERSION_1_2", "VK_API_VERSION_1_3")
    probe = once(probe, "    VkDevice dev;", CAPS + "    VkDevice dev;")
    probe = once(probe, "    VkPipeline p;", STAGE + "    VkPipeline p;")
    probe = once(probe, "    VK(vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &pipeline, nullptr, &p));",
                 (HERE / "cache.inc").read_text())
    lo = probe.index("    require(expected.size()")
    hi = probe.index("    constexpr uint32_t poison", lo)
    probe = probe[:lo] + '''
    require(src.size() == expected.size() && src.size() % 64 == 0
            && src.size() <= 65536, "invalid dword span");
    const auto count = static_cast<uint32_t>(src.size());
''' + probe[hi:]
    probe = once(probe, "    vkDestroyCommandPool(", """
    ok = ok && std::memcmp(buffers[1].cpu, src.data(), src.size()*4) == 0;
    vkDestroyCommandPool(""")
    # Fail even if the loader silently ignores a missing implicit layer.
    probe = once(probe, "    VkInstance instance;", """
    const char* validation = "VK_LAYER_KHRONOS_validation";
    if (run) {
        create.enabledLayerCount = 1;
        create.ppEnabledLayerNames = &validation;
    }
    VkInstance instance;""")
    (work / "run.cpp").write_text(probe)
    sp.run(["g++", "-std=c++17", "-O2", "run.cpp", "-l:libvulkan.so.1", "-o", "probe"],
           cwd=work, check=True)


def dispatch(args, work, width, family=None, expected=0):
    icd = (args.icds / ("radeon_icd.json" if family else "lvp_icd.json")).resolve(strict=True)
    env = dict(os.environ, VK_DRIVER_FILES=str(icd), VK_ICD_FILENAMES=str(icd),
               TEST_WIDTH=str(width), MESA_SHADER_CACHE_DISABLE="true")
    for key in ("VK_ADD_DRIVER_FILES", "RADV_DEBUG", "RADV_FORCE_FAMILY", "VK_INSTANCE_LAYERS"):
        env.pop(key, None)
    if family:
        env.update(RADV_FORCE_FAMILY=family, RADV_DEBUG="shaders,shaderstats")
        cmd = ["./probe", "compile", "test.spv"]
    else:
        env["VK_INSTANCE_LAYERS"] = "VK_LAYER_KHRONOS_validation"
        cmd = ["./probe", "check", "test.spv", "input", "reference"]
    out = sp.run(cmd, cwd=work, env=env, text=True, capture_output=True)
    log = out.stdout + out.stderr
    if out.returncode != expected or re.search(r"Validation Error|VUID-|\bERROR\b", log, re.I):
        raise RuntimeError(f"{cmd} returned {out.returncode} {log[:900]} {log[-400:]}")
    if family:
        if f"Null hardware (RADV {family.upper()})" not in out.stdout or "s_endpgm" not in out.stderr:
            raise RuntimeError("Expected a null RADV pipeline")
    elif "llvmpipe" not in out.stdout or "available=8..8" not in out.stdout:
        raise RuntimeError("Expected the 8-lane Mesa CPU control")
    elif expected != 3 and "reloaded cache bytes=" not in out.stdout:
        raise RuntimeError("Missing CPU cache round trip")
    return log


def check(args, work):
    declines = 0
    for name, data in rejected():
        (work / "guest").write_bytes(data)
        out = sp.run(["./lower", "guest", "32"], cwd=work, capture_output=True)
        if out.returncode != 3 or out.stdout or not out.stderr.startswith(b"declined: "):
            raise ValueError(f"Bad refusal for {name}: {out.stderr}")
        declines += 1
    # A narrower table stride can validate as DXIL yet still alias host slots.
    wrong = encode([], 2)
    wrong[5] = 0xfa000010
    (work / "guest").write_bytes(carrier(wrong, 32, offset=4, stride=4))
    if sp.run(["./lower", "guest", "32"], cwd=work, capture_output=True).returncode != 3:
        raise ValueError("Accepted aliased slots")
    sp.run(["./lower", "guest", "--dxil-only", "host.dxil"], cwd=work, check=True)
    try:
        host.dispatch(host.read(work), stream(64))
    except host.AliasedStore:
        declines += 1
    else:
        raise ValueError("Expected alias in deliberately malformed host control")
    print(f"{declines} unsupported inputs refused before assembly, including a dxv-valid slot alias")
    modules, variants, cache_lengths = set(), set(), set()
    accepted = pipelines = software = comparisons = negative = 0
    for name, ops, result in cases():
        code = encode(ops, result)
        decoded = llvm_decode(args.llvm, code, ops)
        twin = None
        for wave in (32, 64):
            (work / "guest").write_bytes(carrier(code, wave))
            text = sp.check_output(["./lower", "guest", str(wave), "host.dxil"], cwd=work)
            dxil = host.read(work)
            (work / "out.spvasm").write_bytes(text)
            sp.run(["spirv-as", "--target-env", TARGET, "out.spvasm", "-o", "test.spv"],
                   cwd=work, check=True)
            sp.run(["spirv-val", "--target-env", TARGET, "test.spv"], cwd=work, check=True)
            binary = (work / "test.spv").read_bytes()
            if twin is not None and twin != binary:
                raise ValueError("Unexpected subgroup-sensitive output")
            twin = binary
            modules.add(binary)
            accepted += 1
            run_id = f"{name}-{wave}"
            if args.output:
                dest = args.output / run_id
                dest.mkdir()
                for f in ("guest", "out.spvasm", "test.spv", "host.dxil"):
                    shutil.copyfile(work / f, dest / f)
                (dest / "llvm.txt").write_text("\n".join(decoded)+"\n")
            for family in FAMILIES:
                log = dispatch(args, work, wave, family)
                if args.output:
                    (dest / f"{family}.txt").write_text(log)
                variants.add((family, wave, binary))
                pipelines += 1
            # Exact width is unsupported on this software driver. Confirm the
            # gate before opting into the independent-lane software control.
            dispatch(args, work, wave, expected=3)
            for groups in (1, 7, 31):
                src = stream(64 * groups)
                ref = [reference(ops, result, i % 64, x) for i, x in enumerate(src)]
                if host.dispatch(dxil, src) != ref:
                    raise ValueError("Host DXIL model disagrees with the guest reference")
                (work / "input").write_bytes(words(src))
                (work / "reference").write_bytes(words(ref))
                cpu_log = dispatch(args, work, 8)
                cache_lengths.add(int(re.search("reloaded cache bytes=(\\d+)", cpu_log)[1]))
                software += 1
                comparisons += len(ref)
            ref[-1] ^= 1
            (work / "reference").write_bytes(words(ref))
            dispatch(args, work, 8, expected=2)
            negative += 1
            print(f"{run_id} {len(decoded)} guest instructions → {len(binary)} SPIR-V bytes")
    if len(variants) != pipelines:
        raise ValueError("Unexpected pipeline identity collision")
    print(f"CPU cache roundtrip sizes {sorted(cache_lengths)}, four local rejection controls each")
    if len(modules)*2 != accepted:
        raise ValueError("Distinct kernels collapsed")
    print(f"{accepted} guest programs and validated Jaxe DXIL controls, {len(modules)} unique modules")
    print(f"{pipelines} RADV pipelines compiled, {accepted} unsupported exact-width CPU requests refused")
    print(f"{software} validated CPU dispatches, {comparisons} dwords matched, "
          f"{negative} intentionally wrong outputs detected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, required=True, help="trusted #18 reports/next-frame checkout")
    parser.add_argument("--engine", type=Path, default=HERE.parents[2])
    parser.add_argument("--output", type=Path, help="fresh directory for generated artifacts")
    parser.add_argument("--icds", type=Path, default=Path("/usr/share/vulkan/icd.d"))
    parser.add_argument("--llvm", default="libLLVM.so.19.1")
    options = parser.parse_args()
    if options.output:
        options.output.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(options, work)
        check(options, work)
