"""Run at the root of Jaxe #12. Requires the jaxe-shader debug rlib, DXC and dxv.

Only synthetic shader inputs. Exercises Jaxe's GFX10-to-DXIL path, the metadata
consumer, and desktop DXC's DXIL and Vulkan outputs. No GPU or game is used.
"""
import argparse
import os
from pathlib import Path
import struct
import subprocess as sp
from tempfile import TemporaryDirectory
import zlib

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
PIPE = Path("crates/jaxe-gpu/src/pipeline.rs")


def synthetic(groupsize, wave):
    """Construct a single compute record using crates/jaxe-shader/src/native.rs."""
    code = struct.pack("<I", 0xBF810000)  # s_endpgm, no data accesses
    payload = bytearray(0x100)
    struct.pack_into("<Q", payload, 0, 6)
    for offset in [8, 16, 24, 32, 40, 48, 72]:
        struct.pack_into("<Q", payload, offset, 0xDEADBEEFDEADBEEF)
    record = 0x70
    struct.pack_into("<Q", payload, 0x60, record)
    struct.pack_into("<QQ", payload, record, len(payload), len(code))
    struct.pack_into("<I", payload, record + 0x14, 32 if wave == 32 else 0)
    struct.pack_into("<I", payload, record + 0x50, 32)
    struct.pack_into("<3I", payload, record + 0x54 + 0x28, groupsize, 1, 1)
    payload += code
    raw = struct.pack("<4sIQ", b"FSSM", 0x101, len(payload)) + payload
    packed = zlib.compress(raw)
    blob = struct.pack("<4sIQQ", b"XBCH", 3, len(packed), len(raw)) + packed
    stub = b"BC\xc0\xde"  # Magic alone, deliberately no usable bitcode
    xdat = struct.pack("<4sIIIII", b"XDAT", 1, 0x24, 13, 48 + len(stub), len(blob))
    data = xdat + stub + blob
    data += bytes(-len(data) % 4)
    program = struct.pack("<II4sIII", 0x50066, 6 + len(data) // 4, b"DXIL", 0x106,
                          16 + len(xdat), len(stub)) + data
    return struct.pack("<4s16xIIII4sI", b"DXBC", 1, len(program) + 44, 1, 36,
                       b"DXIL", len(program)) + program


RUST = r"""
#![allow(dead_code)]
extern crate real_shader as jaxe_shader;
use jaxe_shader::{Container, FourCC, DxilProgram, HwStage, NativeProgram, emit, native, native_programs};
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::{Arc, OnceLock, atomic::{AtomicUsize, Ordering::Relaxed}};
mod host { pub struct Plan; }
struct Counter;
static ALLOCS: AtomicUsize = AtomicUsize::new(0);
#[global_allocator]
static COUNT: Counter = Counter;
unsafe impl GlobalAlloc for Counter {
    unsafe fn alloc(&self, l:Layout) -> *mut u8 {
        ALLOCS.fetch_add(1, Relaxed);
        unsafe { System.alloc(l) }
    }
    unsafe fn dealloc(&self, ptr:*mut u8,l:Layout) { unsafe { System.dealloc(ptr,l); } }
}

fn translated(group:u32, wave:u32) -> (emit::HostShader, NativeProgram) {
    let path = format!("toy-{group}-{wave}");
    let bytes = std::fs::read(&path).unwrap();
    let c = Container::parse(&bytes).unwrap();
    let part = c.part(FourCC::DXIL).unwrap().data;
    let dx = DxilProgram::parse(part).unwrap();
    assert!(dx.xbox_extras().xdat && !dx.is_standard_layout());
    assert_eq!(dx.bitcode, b"BC\xc0\xde");
    let native = native_programs(part).unwrap();
    assert_eq!(native.len(), 1);
    let p = native.into_iter().next().unwrap();
    assert_eq!(p.stage, HwStage::Cs);
    assert_eq!(p.wave64, wave == 64);
    assert_eq!(p.code, 0xbf810000u32.to_le_bytes());
    assert!(matches!(p.io,native::StageIo::Cs(io) if io.threads == [group,1,1]));
    let h = emit::translate(&bytes).unwrap();
    let out = Container::parse(&h.dxil).unwrap();
    assert!(DxilProgram::parse(out.part(FourCC::DXIL).unwrap().data).unwrap().is_standard_layout());
    std::fs::write(format!("{path}.dxil"), &h.dxil).unwrap();
    (h,p)
}

fn main() {
    let pc = std::fs::read("pc32.dxil").unwrap();
    let c = Container::parse(&pc).unwrap();
    let part = c.part(FourCC::DXIL).unwrap().data;
    assert!(DxilProgram::parse(part).unwrap().is_standard_layout());
    assert!(native_programs(part).unwrap().is_empty());
    assert!(matches!(emit::translate(&pc), Err(jaxe_shader::ShaderError::Unsupported{..})));
    let (host, p) = translated(32, 32);
    let (b, _) = translated(32, 64);
    let (c, _) = translated(64, 32);
    let (d, _) = translated(64, 64);
    assert_ne!(host.dxil, c.dxil);
    println!("Same ISA bytes, changed group width: different host DXIL. No-op wave flag alone identical for both widths: {}",
             host.dxil == b.dxil && c.dxil == d.dxil);
    compare(&host, &p);
}

fn compare(host: &emit::HostShader, model: &NativeProgram) {
    const END: u32 = 0xbf81_0000;
    const IMAGE:u32 = 0xf020_0000;
    const GLOBAL:u32 = 0xdc70_8000;
    // Control flow includes a back-edge, a self-loop, a target crossing an
    // instruction boundary, a conditional branch over end, and data after end.
    let cases: &[&[u32]] = &[
        &[END], &[END, GLOBAL,0,IMAGE,0], &[0xbf85_0001, END, IMAGE,0,END],
        &[0xbf82_ffff], &[0xbf85_ffff, GLOBAL,0,END],
        &[0xbf85_0001, GLOBAL,0,END], &[0xbf82_7fff,END], &[0xbe80_2000,END],
        &[0xe070_0000,0,END], &[GLOBAL,0,END], &[0xdc70_4000,0,END], &[IMAGE,0,END],
        &[GLOBAL,0,IMAGE,0,END], &[0xe040_0000,0,END], &[0xf018_0000,0,END],
        &[0xf440_0000,0,0xbf85_fffd,END], &[0xf044_0000,0,END], &[0xbf82_0002,IMAGE,0,END],
        &[0xbe80_2100,END], &[GLOBAL], &[],
    ];
    let stages = [HwStage::Ls, HwStage::Hs, HwStage::Gs, HwStage::Es, HwStage::Vs,
                  HwStage::Ms, HwStage::Ps, HwStage::Cs];
    let make = |i:usize, stage:HwStage, wave64:bool, marker:u8, cut:usize| {
        let mut p = model.clone();
        p.stage = stage;
        p.wave64 = wave64;
        p.code = cases[i].iter().flat_map(|w| w.to_le_bytes()).collect();
        p.code.truncate(p.code.len().saturating_sub(cut));
        p.io = if stage == HwStage::Cs {
            native::StageIo::Cs(native::ComputeIo { rsrc2:0, threads:[marker as u32,2,1] })
        } else { native::StageIo::None };
        p.used = vec![native::UsedResource {
            kind:native::ResourceType::Uav, root:native::RootType::Table,
            table_offset_dwords:2, lower_bound:marker.into(), stride:4, dwords:4, user_data:1, slot:marker,
        }];
        p
    };
    let mut total = [0usize;2];
    let mut count = 0;
    let mut flags = [0usize;8];
    for (s,&stage) in stages.iter().enumerate() {
        for first in 0..cases.len() {
            for second in 0..cases.len() {
                for cut in 0..=3 {
                    for wave in [false,true] {
                        // Vary which program owns the first supported resource
                        // list independently of which supplies the compute size.
                        let list = vec![
                            make(first,stage,wave,1,0),
                            make(second,stages[(first+s)%8],!wave,2,cut),
                            make((first+second)%cases.len(), HwStage::Cs,wave,3,0),
                        ];
                        let owner = list.iter().find(|p| matches!(p.stage,
                            HwStage::Cs|HwStage::Ps|HwStage::Vs|HwStage::Ms)).unwrap().used.clone();
                        let dims = list.iter().find_map(|p| if let native::StageIo::Cs(io)=p.io {
                            Some(io.threads)
                        } else {None});
                        let old_list = list.clone();
                        let (left,right) = (host.clone(),host.clone());
                        ALLOCS.store(0,Relaxed);
                        let a = base::native_half(left,old_list);
                        let ac = ALLOCS.load(Relaxed);
                        ALLOCS.store(0,Relaxed);
                        let b = head::native_half(right,list);
                        let bc = ALLOCS.load(Relaxed);
                        assert_eq!((a.stores,a.stores_by_address,a.stores_images),
                                   (b.stores,b.stores_by_address,b.stores_images));
                        assert_eq!(a.used,b.used);
                        assert_eq!(a.threads,b.threads);
                        assert_eq!(b.threads,dims);
                        assert_eq!(b.used,owner);
                        assert_eq!(a.host,b.host);
                        assert!(bc <= ac);
                        let mask = b.stores as usize + 2*b.stores_by_address as usize + 4*b.stores_images as usize;
                        flags[mask] += 1;
                        total[0] += ac;
                        total[1] += bc;
                        count += 1;
                    }
                }
            }
        }
    }
    assert_eq!(count,28224);
    assert_eq!(flags.iter().filter(|&&v|v!=0).count(),6);
    assert!(total[1] < total[0]);
    println!("{count} three-program comparisons, flag histogram {flags:?}, allocation calls {total:?}");
}
"""


def section(src, first, after):
    start = src.index(first)
    return src[start:src.index(after, start)]


def consumer(src, name, classifier):
    metadata = section(src, "pub(crate) struct Translated {", "impl Shader {")
    function = section(src, "pub(super) fn native_half(", "/// The console's ray-tracing structure builder")
    return f"mod {name} {{ use super::*;\n{metadata}\n{function}\n{classifier}\n}}\n"


def build_probe(folder, debug):
    old = sp.check_output(["git", "show", f"{BASE}:{PIPE.as_posix()}"], encoding="utf-8")
    head = PIPE.read_text(encoding="utf-8")
    stores = (PIPE.parent / "pipeline/stores.rs").read_text(encoding="utf-8")
    source = RUST
    source += consumer(old, "base", section(old, "fn stores(program:", "#[repr(C)]\nstruct Pipeline"))
    source += consumer(head, "head", f"mod stores {{\n{stores}\n}}")
    rust = folder / "probe.rs"
    rust.write_text(source, encoding="utf-8")
    exe = folder / ("probe.exe" if os.name == "nt" else "probe")
    sp.run(["rustc", "--edition=2024", "-O", "-L", f"dependency={debug / 'deps'}",
            "--extern", f"real_shader={debug / 'libjaxe_shader.rlib'}", rust, "-o", exe], check=True)
    for group in [32, 64]:
        for wave in [32, 64]:
            (folder / f"toy-{group}-{wave}").write_bytes(synthetic(group, wave))
    sp.run([exe], cwd=folder, check=True, timeout=120)


HLSL = """
RWStructuredBuffer<uint> outputData : register(u3,space2);
[numthreads(64,1,1)]
[WaveSize(WIDTH)]
void main(uint i : SV_DispatchThreadID) {
    outputData[i] = WaveActiveSum(i+1);
}
"""


def desktop(folder, dxc, dxv):
    print(sp.check_output([dxc, "--version"], text=True).strip(), flush=True)
    for width in [32, 64]:
        src = folder / "shader.hlsl"
        src.write_text(HLSL.replace("WIDTH", str(width)), encoding="utf-8")
        common = [dxc, "-T", "cs_6_6", "-E", "main", "-O3", src]
        dxil = folder / f"pc{width}.dxil"
        sp.run([*common, "-Fo", dxil], check=True)
        dump = validated_dump(dxil, dxc, dxv)
        for expected in [f"WaveSize={width}", "NumThreads=(64,1,1)", "u3,space2",
                         "dx.op.waveActiveOp", 'target triple = "dxil-ms-dx"']:
            if expected not in dump:
                raise ValueError(f"DXIL did not contain {expected}")
        spv = folder / f"pc{width}.spv"
        listing = folder / f"pc{width}.asm"
        out = sp.run([*common, "-spirv", "-fspv-target-env=vulkan1.3", "-Fo", spv, "-Fc", listing],
                     check=True, capture_output=True, text=True)
        if "wave size is not supported" not in (out.stderr + out.stdout).lower():
            raise ValueError("DXC wave warning changed, inspect the new SPIR-V output")
        assembly = listing.read_text(encoding="utf-8")
        for expected in ["OpGroupNonUniformIAdd", "LocalSize 64 1 1", "DescriptorSet 2", "Binding 3"]:
            if expected not in assembly:
                raise ValueError(f"SPIR-V did not contain {expected}")
        if spv.read_bytes()[:4] != struct.pack("<I", 0x07230203):
            raise ValueError("Missing SPIR-V header")
    if (folder / "pc32.dxil").read_bytes() == (folder / "pc64.dxil").read_bytes():
        raise ValueError("DXIL outputs unexpectedly match")
    if (folder / "pc32.spv").read_bytes() != (folder / "pc64.spv").read_bytes():
        raise ValueError("SPIR-V encoding changed, inspect subgroup metadata")
    print("Wave sizes 32 and 64: distinct DXIL, identical Vulkan 1.3 SPIR-V. Two DXC warnings.", flush=True)


def validated_dump(path, dxc, dxv):
    result = sp.run([dxv, path], check=True, capture_output=True, text=True)
    if "validation succeeded" not in (result.stdout + result.stderr).lower():
        raise ValueError("Unexpected dxv result")
    return sp.check_output([dxc, "-dumpbin", path], text=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dxc", default="dxc")
    cli.add_argument("--dxv", default="dxv")
    opts = cli.parse_args()
    debug = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "debug"
    if not (debug / "libjaxe_shader.rlib").is_file():
        raise SystemExit("First run cargo build --locked -p jaxe-shader --lib")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        desktop(folder, opts.dxc, opts.dxv)
        build_probe(folder, debug)
        for group in [32, 64]:
            for wave in [32, 64]:
                dump = validated_dump(folder / f"toy-{group}-{wave}.dxil", opts.dxc, opts.dxv)
                if f"NumThreads=({group},1,1)" not in dump:
                    raise ValueError("Thread group size lost in translation")
        print("dxv accepted six host shaders. All four Jaxe outputs preserved thread group size.")


if __name__ == "__main__":
    main()
