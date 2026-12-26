"""Check explicit subgroup sizes on offline RADV targets and CPU Vulkan."""
import argparse
import os
from pathlib import Path
import re
import struct
import subprocess as sp
import tempfile

from native import HLSL, desktop

CAPS = r"""
    VkPhysicalDeviceSubgroupSizeControlProperties limits{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_PROPERTIES};
    VkPhysicalDeviceSubgroupProperties groups{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
    groups.pNext = &limits;
    VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    p2.pNext = &groups;
    vkGetPhysicalDeviceProperties2(gpu, &p2);
    VkPhysicalDeviceSubgroupSizeControlFeatures control{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_SIZE_CONTROL_FEATURES};
    VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
    features.pNext = &control;
    vkGetPhysicalDeviceFeatures2(gpu, &features);
    const char* requested = std::getenv("TEST_WIDTH");
    require(requested != nullptr, "width required");
    const auto width = uint32_t(std::atoi(requested));
    std::printf("request=%u available=%u..%u\n", width, limits.minSubgroupSize, limits.maxSubgroupSize);
    if (props.apiVersion < VK_API_VERSION_1_3 || !control.subgroupSizeControl ||
        !control.computeFullSubgroups || !(groups.supportedStages & VK_SHADER_STAGE_COMPUTE_BIT) ||
        !(groups.supportedOperations & VK_SUBGROUP_FEATURE_ARITHMETIC_BIT) ||
        !(limits.requiredSubgroupSizeStages & VK_SHADER_STAGE_COMPUTE_BIT) ||
        !width || (width & (width - 1)) || width < limits.minSubgroupSize ||
        width > limits.maxSubgroupSize || 64 % width ||
        64 / width > limits.maxComputeWorkgroupSubgroups) {
        vkDestroyInstance(instance, nullptr);
        return 3;
    }
    device.pNext = &control;
"""

STAGE = r"""
    VkPipelineShaderStageRequiredSubgroupSizeCreateInfo need{
        VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_REQUIRED_SUBGROUP_SIZE_CREATE_INFO};
    need.requiredSubgroupSize = width;
    pipeline.stage.pNext = &need;
    pipeline.stage.flags = VK_PIPELINE_SHADER_STAGE_CREATE_REQUIRE_FULL_SUBGROUPS_BIT;
"""


def source(path):
    # Keep the original descriptor set 2, binding 3. The BC1 harness provides
    # a host-coherent guarded output, one dispatch and two unused input buffers.
    code = path.read_text()
    for old, new in [
        ("VK_API_VERSION_1_2", "VK_API_VERSION_1_3"),
        ("    VkDevice dev;", CAPS + "    VkDevice dev;"),
        ("    VkPipeline p;", STAGE + "    VkPipeline p;"),
        ("bindings[i].binding = i;", "bindings[i].binding = i + (i == 2);"),
        ("write.dstBinding = i;", "write.dstBinding = i + (i == 2);"),
        ("info.setLayoutCount = 1;", "info.setLayoutCount = 3;"),
        ("info.pSetLayouts = &layout;", "VkDescriptorSetLayout sets[]={layout,layout,layout}; info.pSetLayouts=sets;"),
        ("root, 0, 1, &set", "root, 2, 1, &set"),
    ]:
        if code.count(old) != 1:
            raise ValueError(f"Check shared Vulkan probe around {old}")
        code = code.replace(old, new)
    return code


def run(work, icds, path):
    desktop(work, "dxc", "dxv")
    (work / "control.hlsl").write_text(HLSL.replace("WIDTH", "8"))
    sp.run(["dxc", "-T", "cs_6_6", "-E", "main", "-O3", "control.hlsl", "-spirv",
            "-fspv-target-env=vulkan1.3", "-Fo", "pc8.spv"], cwd=work, capture_output=True, check=True)
    if (work / "pc8.spv").read_bytes() != (work / "pc32.spv").read_bytes():
        raise ValueError("Control subgroup metadata changed")
    sp.run(["spirv-val", "--target-env", "vulkan1.3", "pc32.spv"], cwd=work, check=True)
    (work / "wave.cpp").write_text(source(path))
    sp.run(["g++", "-std=c++17", "-O2", "wave.cpp", "-l:libvulkan.so.1", "-o", "wave"],
           cwd=work, check=True)
    (work / "dummy").write_bytes(bytes((256 + 32) * 12))
    # This Mesa CPU configuration maps adjacent work items to adjacent lanes.
    sums = [sum(range(i + 1, i + 9)) for i in range(0, 64, 8) for _ in range(8)]
    (work / "ref").write_bytes(struct.pack("<64I", *sums))
    for family in ("navi21", "navi31", "gfx1201", "lvp"):
        cpu = family == "lvp"
        name = "lvp_icd.json" if cpu else "radeon_icd.json"
        env = dict(os.environ, VK_DRIVER_FILES=str(icds / name), MESA_SHADER_CACHE_DISABLE="true")
        if cpu:
            env.pop("RADV_FORCE_FAMILY", None)
            env.pop("RADV_DEBUG", None)
            cmd = ["./wave", "check", "pc8.spv", "dummy", "ref"]
        else:
            env.update(RADV_FORCE_FAMILY=family, RADV_DEBUG="shaders,shaderstats")
            cmd = ["./wave", "compile", "pc32.spv"]
        for width in (8, 32, 64):
            env["TEST_WIDTH"] = str(width)
            result = sp.run(cmd, cwd=work, env=env, capture_output=True, text=True)
            summary = result.stdout.strip().replace("\n", " ")
            expected_range = "8..8" if cpu else "32..64"
            if f"available={expected_range}" not in summary or (not cpu and family.upper() not in summary):
                raise RuntimeError(f"Different target or sizes: {summary} {result.stderr[-512:]}")
            if (width == 8) != cpu:
                if result.returncode != 3 or "s_endpgm" in result.stderr:
                    raise RuntimeError(f"Expected preflight refusal: {summary}")
                print(summary, "declined before device and pipeline creation")
                continue
            if result.returncode:
                raise RuntimeError(f"Failed request: {summary} {result.stderr[-512:]}")
            if cpu:
                print(summary, "matched 64 software outputs and guard")
                continue
            cluster = rf"p_reduce .*op:iadd32 cluster_size:{width}\b"
            lane = rf"v_readlane_b32 [^\n]*, {width - 1}\s+;"
            if not all(re.search(pattern, result.stderr) for pattern in (cluster, lane, "s_endpgm")):
                raise RuntimeError(f"Inspect ACO diagnostics: {summary}")
            print(summary, "ACO cluster", width, "ISA reads lane", width - 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--icds", type=Path, default=Path("/usr/share/vulkan/icd.d"))
    parser.add_argument("--probe", type=Path, default=Path(__file__).resolve().parents[1] / "bc1/probe.cpp")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp), args.icds.resolve(), args.probe)
