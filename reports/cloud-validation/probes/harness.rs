extern crate self as jaxe_shader;
pub use real_shader::{HwStage, NativeProgram, UsedResource, emit, native};
pub mod gfx10 {
    pub use real_shader::gfx10::{Encoding, Instruction};
    pub fn decode(code: &[u8]) -> Result<Vec<Instruction>, real_shader::ShaderError> {
        crate::DECODES.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        real_shader::gfx10::decode(code)
    }
}
use std::{
    alloc::{GlobalAlloc, Layout, System},
    sync::{
        Arc, OnceLock,
        atomic::{AtomicUsize, Ordering::Relaxed},
    },
};
mod host {
    pub struct Plan;
}
struct Counting;
#[global_allocator]
static COUNTING: Counting = Counting;
static DECODES: AtomicUsize = AtomicUsize::new(0);
static BYTES: AtomicUsize = AtomicUsize::new(0);
static CALLS: AtomicUsize = AtomicUsize::new(0);
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        CALLS.fetch_add(1, Relaxed);
        BYTES.fetch_add(layout.size(), Relaxed);
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        BYTES.fetch_add(new_size, Relaxed);
        CALLS.fetch_add(1, Relaxed);
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}
fn host() -> emit::HostShader {
    emit::HostShader {
        stage: HwStage::Cs,
        dxil: vec![],
        user_data: vec![],
        samplers: vec![],
        static_samplers: vec![],
        root_cbvs: vec![],
        root_srvs: vec![],
        root_uavs: vec![],
        root_indexed_views: vec![],
        half_views: vec![],
        half_accesses: 0,
        lds_meetings: [0; 2],
        constant_reads: vec![],
        slot_views: vec![],
    }
}
fn program(words: &[u32]) -> NativeProgram {
    NativeProgram {
        stage: HwStage::Cs,
        wave64: false,
        vgprs: 32,
        layout: vec![],
        used: vec![],
        io: native::StageIo::Cs(native::ComputeIo {
            rsrc2: 0,
            threads: [8, 8, 1],
        }),
        code: words.iter().flat_map(|w| w.to_le_bytes()).collect(),
    }
}
fn reset() {
    DECODES.store(0, Relaxed);
    BYTES.store(0, Relaxed);
    CALLS.store(0, Relaxed);
}
fn read() -> [usize; 3] {
    [
        DECODES.load(Relaxed),
        CALLS.load(Relaxed),
        BYTES.load(Relaxed),
    ]
}
fn check(ps: Vec<NativeProgram>) -> ([usize; 3], [usize; 3]) {
    let a = ps.clone();
    reset();
    let x = base::native_half(host(), a);
    let ra = read();
    reset();
    let y = head::native_half(host(), ps);
    let rb = read();
    assert_eq!(
        (
            x.stores,
            x.stores_by_address,
            x.stores_images,
            x.threads,
            x.used,
            x.host
        ),
        (
            y.stores,
            y.stores_by_address,
            y.stores_images,
            y.threads,
            y.used,
            y.host
        )
    );
    for (a, b) in ra.iter().zip(&rb) {
        assert!(b <= a);
    }
    (ra, rb)
}
fn main() {
    const END: u32 = 0xbf81_0000;
    let basic = [0x0600_0200; 2000];
    let mut alu = basic.to_vec();
    alu.push(END);
    let mut mix = vec![];
    for _ in 0..500 {
        mix.extend_from_slice(&[0x0600_0200, 0xe030_0000, 0, 0xf020_0000, 0, 0xe070_0000, 0]);
    }
    mix.push(END);
    let complete = [0xdc70_0000, 0, 0xf020_0000, 0, END];
    let invalid = [0xe030_0000];
    let mut perf_ok = true;
    for (name, ps) in [
        ("ALU", vec![program(&alu)]),
        ("mixed", vec![program(&mix)]),
        ("saturated", vec![program(&complete), program(&alu)]),
        ("bad", vec![program(&invalid)]),
        ("empty", vec![]),
    ] {
        let (a, b) = check(ps);
        println!(
            "{name}: [decoder calls, allocation requests, requested bytes] baseline {a:?}, candidate {b:?}"
        );
        if name == "ALU" || name == "mixed" {
            perf_ok &= b[0] == 1 && b[2] * 2 <= a[2];
        }
    }
    let mut checked = 0;
    let mut single = vec![];
    for op in 0..=255 {
        for first in [
            0xbe80_0000 | op << 8,
            0xf400_0000 | op << 18,
            0xf000_0000 | (op & 127) << 18 | op >> 7,
            0xe000_0000 | op << 18,
            0xe800_0000 | (op & 7) << 16,
            0xdc00_0000 | (op & 127) << 18,
            0xdc00_4000 | (op & 127) << 18,
            0xdc00_8000 | (op & 127) << 18,
        ] {
            let code = [
                first,
                if first >> 26 == 0x3a {
                    (op & 8) << 18
                } else {
                    0
                },
                END,
            ];
            let p = if first >> 23 == 0x17d {
                program(&[first, END])
            } else {
                program(&code)
            };
            let q = program(&[0xf020_0000, 0, END]);
            let z = program(&[0xf440_0000, 0, END]);
            check(vec![p.clone()]);
            check(vec![q.clone(), p.clone()]);
            check(vec![p.clone(), z, q]);
            checked += 3;
            single.push(p);
        }
    }
    let mut seed = 0x456789ab_u32;
    let mut rand = || {
        seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
        seed
    };
    for _ in 0..10000 {
        let mut ps = vec![];
        for _ in 0..(rand() % 5 + 1) {
            let mut p = program(&[]);
            for _ in 0..(rand() % 9 + 1) {
                let code = &single[rand() as usize % single.len()].code;
                p.code.extend_from_slice(&code[..code.len() - 4]);
            }
            p.code.extend_from_slice(&END.to_le_bytes());
            if rand() % 7 == 0 {
                p.code.pop();
            }
            ps.push(p);
        }
        check(ps);
        checked += 1;
    }
    println!("{checked} differential cases matched.");
    assert!(
        perf_ok,
        "single-program ALU and mixed workloads should decode once and request <=50% allocation bytes"
    );
}
