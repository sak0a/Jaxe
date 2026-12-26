// run.py inserts unedited sections from ea616ed or the checkout at marked
// lines. D3D12 calls below *record* root changes and interpret the signature
// against the clamp outputs from CPU Vulkan. No device or timing inference.
#![allow(non_snake_case, non_camel_case_types, dead_code, unused_variables, unused_unsafe)]
use std::cell::{Cell, RefCell};
use std::sync::atomic::{AtomicUsize, Ordering};

mod host {
    pub fn on_wine() -> bool { std::env::args().nth(1).as_deref() == Some("wine") }
}
extern crate self as windows;
mod core {
    pub trait Interface { fn as_raw(&self) -> u32; }
    impl Interface for u32 { fn as_raw(&self) -> u32 { *self } }
}
extern crate self as tracing;
#[macro_export]
macro_rules! warn {
    ($($tokens:tt)*) => {{}};
}

#[derive(Clone, Debug)]
struct ID3D12Resource(Vec<u32>);
type ID3D12RootSignature = u32;
#[derive(Clone, Copy, Default)]
struct D3D12_INDIRECT_ARGUMENT_DESC_0_1 {
    RootParameterIndex: u32,
    DestOffsetIn32BitValues: u32,
    Num32BitValuesToSet: u32,
}
#[derive(Clone, Copy, Default)]
struct D3D12_INDIRECT_ARGUMENT_DESC_0 {
    Constant: D3D12_INDIRECT_ARGUMENT_DESC_0_1,
}
#[derive(Clone, Copy, Default)]
struct D3D12_INDIRECT_ARGUMENT_DESC {
    Type: u32,
    Anonymous: D3D12_INDIRECT_ARGUMENT_DESC_0,
}
struct D3D12_COMMAND_SIGNATURE_DESC {
    ByteStride: u32,
    NumArgumentDescs: u32,
    pArgumentDescs: *const D3D12_INDIRECT_ARGUMENT_DESC,
    NodeMask: u32,
}
const D3D12_INDIRECT_ARGUMENT_TYPE_CONSTANT: u32 = 5;
const D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH: u32 = 2;
struct ID3D12CommandSignature(Option<(u32, u32, u32)>);
struct ID3D12Device;
struct Host { device: ID3D12Device }
fn host() -> Option<Host> { Some(Host { device: ID3D12Device }) }
static CREATES: AtomicUsize = AtomicUsize::new(0);

impl ID3D12Device {
    unsafe fn CreateCommandSignature(
        &self, desc: &D3D12_COMMAND_SIGNATURE_DESC, root: &u32,
        result: &mut Option<ID3D12CommandSignature>,
    ) -> Result<(), ()> {
        CREATES.fetch_add(1, Ordering::Relaxed);
        assert_eq!((desc.ByteStride, desc.NumArgumentDescs, desc.NodeMask), (16, 2, 0));
        // SAFETY: extracted create() provides two argument descriptors.
        let args = unsafe { std::slice::from_raw_parts(desc.pArgumentDescs, 2) };
        assert_eq!((args[0].Type, args[1].Type), (5, 2));
        let c = args[0].Anonymous.Constant;
        assert_eq!(c.Num32BitValuesToSet, 1);
        if *root == 0 { return Err(()); }
        *result = Some(ID3D12CommandSignature(Some((
            *root, c.RootParameterIndex, c.DestOffsetIn32BitValues,
        ))));
        Ok(())
    }
}
fn host_signature(kind: u32, stride: u32) -> Option<&'static ID3D12CommandSignature> {
    assert_eq!((kind, stride), (2, 12));
    Some(&ID3D12CommandSignature(None))
}

struct Shader { hash: String }
struct Stage { shader: Shader, user_data: Option<(u32, u32)> }
struct HostPipeline { stages: Vec<Stage>, root: u32, base_word: Option<u32> }
mod pipeline { pub mod host { pub(crate) type HostPipeline = crate::HostPipeline; } }
fn group_base(p: &HostPipeline) -> Option<(u32, u32)> {
    Some((p.stages[0].user_data?.0, p.base_word?))
}

const START: usize = 7; // nonzero 4-byte aligned scratch offset
const POISON: u32 = 0x9badbabe;
struct Commands {
    expected: (u32, u32, u32),
    dword: Cell<u32>,
    roots: Cell<u32>,
    indirect: Cell<u32>,
    barrier: Cell<bool>,
    events: RefCell<Vec<[u32; 4]>>,
}
impl Commands {
    fn SetComputeRoot32BitConstant(&self, param: u32, value: u32, dword: u32) {
        assert_eq!((self.expected.0, param, dword), self.expected);
        self.dword.set(value);
        self.roots.set(self.roots.get() + 1);
    }
    fn ExecuteIndirect(
        &self, signature: &ID3D12CommandSignature, n: u32, buffer: &ID3D12Resource,
        offset: u64, counter: Option<()>, counter_offset: u64,
    ) {
        assert_eq!((counter, counter_offset), (None, 0));
        assert!(self.barrier.get());
        assert_eq!(offset % 4, 0);
        self.indirect.set(self.indirect.get() + 1);
        let mut i = (offset / 4) as usize;
        for _ in 0..n {
            if let Some(key) = signature.0 {
                assert_eq!(key, self.expected);
                self.dword.set(buffer.0[i]);
                i += 1;
            }
            let v = &buffer.0[i..i+3];
            self.events.borrow_mut().push([self.dword.get(), v[0], v[1], v[2]]);
            i += 3;
        }
        if signature.0.is_some() { self.dword.set(0); }
    }
}

struct HostList {
    list: Commands,
    size: Cell<u64>,
    cap: u64,
    before: Vec<u32>,
    batch: Vec<u32>,
    charged: Cell<bool>,
}
impl HostList {
    fn budget(&self) -> Option<u64> { Some(256) }
    fn indirect_slot(&self, bytes: u64) -> Option<(ID3D12Resource, u64)> {
        if bytes > self.cap { return None; }
        assert_eq!(self.size.replace(bytes), 0);
        let mut words = vec![POISON; START];
        let output = match bytes {
            128 => &self.batch,
            96 => &self.before,
            _ => panic!("bad reservation"),
        };
        words.extend_from_slice(&output[..bytes as usize/4]);
        Some((ID3D12Resource(words), (4*START) as u64))
    }
    fn note_gpu_work(&self) { assert!(!self.charged.replace(true)); }
}
mod barriers {
    pub enum Wait { ClampAfter }
    pub fn wait(list: &crate::HostList, _: Wait) {
        assert!(list.charged.get());
        assert!(!list.list.barrier.replace(true));
    }
}
struct Clamp(bool);
fn clamp() -> Option<&'static Clamp> { Some(&Clamp(false)) }
fn make_from(_: &ID3D12Device, source: &str) -> Result<Clamp, ()> {
    assert_eq!(source, include_str!("batch.hlsl"));
    if std::env::args().nth(1).unwrap() == "no_shader" { Err(()) } else { Ok(Clamp(true)) }
}
fn record_clamp_at(
    clamp: &Clamp, _: &Commands, dst: (&ID3D12Resource, u64), budget: u64,
    src: (&ID3D12Resource, u64), count: Option<(&ID3D12Resource, u64)>,
    spec: (u32, u32, u32), how: u32,
) -> bool {
    assert_eq!((spec, src.1, how, budget), ((2, 12, 1), 20, 4, 256));
    assert!(count.is_none());
    assert_eq!(dst.1, (4*START) as u64);
    assert_eq!(dst.0.0.len(), START + if clamp.0 { 32 } else { 24 });
    true
}
mod indirect {
    use super::*;
    const SOURCE: &str = include_str!("default.hlsl");
    fn grid() -> ((u32, u32), bool) { ((3440, 1440), true) }
    fn big_render() -> bool { true }
    type Grid = ((u32, u32), bool);
    // @policy
    // @batch
}

struct Args { buffer: ID3D12Resource }
#[derive(Default)]
struct Sent(Option<u32>);
impl Sent {
    fn forget(&mut self, compute: bool, param: u32) {
        assert!(compute);
        assert!(self.0.replace(param).is_none());
    }
}
#[derive(Default)]
struct State { sent: Sent }
impl State {
    fn record(
        &mut self, p: &HostPipeline, list: &HostList, kind: u32, stride: u32,
        max: u32, count: Option<u64>, offset: u64,
    ) -> &'static str {
        const DISPATCH: u32 = 2;
        let args = Args { buffer: ID3D12Resource(vec![]) };
        // @select
        if parts.is_none() { return "unsplit"; }
        // @prepare
        } else {
            unreachable!()
        };
        let Some((storage, at)): Option<(Cow<'_, ID3D12Resource>, u64)> = bounded else {
            return "refused";
        };
        let bounded = &*storage;
        // The probe / reflection gate consumes 12 bytes from at.
        assert_eq!(&bounded.0[at as usize/4..][..3], &list.before[..3]);
        let notes = Cell::new(0);
        let note_indirect = |_: Option<u32>, _: u64| notes.set(notes.get() + 1);
        // @issue
        } else {
            unreachable!()
        }
        assert_eq!(notes.get(), list.list.indirect.get());
        "recorded"
    }
}

fn words(bytes: &[u8]) -> Vec<u32> {
    bytes.chunks_exact(4).map(|w| u32::from_le_bytes(w.try_into().unwrap())).collect()
}

fn main() {
    let mode = std::env::args().nth(1).unwrap();
    let on = mode == "batch";
    let before = words(include_bytes!("base.bin"));
    let batch = words(include_bytes!("batch.bin"));
    let rows = before.len()/64;
    assert_eq!(rows, 128);
    assert_eq!(before.len(), batch.len());
    let run = |i: usize, hash: &str, root, param, word, cap, kind, stride, max, count, offset,
               expected: &str, packed: bool| {
        let p = HostPipeline {
            stages: vec![Stage { shader: Shader { hash: hash.into() }, user_data: Some((param, 12)) }],
            root, base_word: word,
        };
        let list = HostList {
            list: Commands {
                expected: (root, param, word.unwrap_or(0)),
                dword: Cell::new(POISON),
                roots: Cell::new(0),
                indirect: Cell::new(0),
                barrier: Cell::new(false),
                events: RefCell::new(Vec::new()),
            },
            size: Cell::new(0),
            cap,
            before: before[64*i..64*i+24].to_vec(),
            batch: batch[64*i..64*i+32].to_vec(),
            charged: Cell::new(false),
        };
        let mut state = State::default();
        let actual = state.record(&p, &list, kind, stride, max, count, offset);
        assert_eq!(actual, expected, "{hash}");
        let commands = &list.list;
        if actual != "recorded" {
            assert_eq!(list.size.get(), 0);
            assert_eq!(commands.indirect.get(), 0);
            assert!(!commands.barrier.get());
            assert!(!list.charged.get());
            assert!(state.sent.0.is_none());
            return;
        }
        let count = if hash == "63381c3250b287fa" { 3 } else { 8 };
        let (size, indirect, roots) = if packed { (128, 1, 1) } else { (96, count, count + 1) };
        assert_eq!((list.size.get(), commands.indirect.get(), commands.roots.get()),
                   (size, indirect, roots), "{hash}");
        assert_eq!(commands.dword.get(), 0);
        assert_eq!(state.sent.0, Some(param));
        let events = commands.events.borrow();
        assert_eq!(events.len(), count as usize);
        for (i, event) in events.iter().enumerate() {
            assert_eq!(event[0], 65535*i as u32);
            assert_eq!(&event[1..], &list.before[i*3..i*3+3]);
        }
    };
    let hash = "2dc364df5d3278b8";
    for i in 0..rows {
        run(i, hash, 7, 3, Some(5), 128, 2, 12, 1, None, 20, "recorded", on);
    }
    assert_eq!(CREATES.load(Ordering::Relaxed), usize::from(on));
    run(0, "71883e40620a567a", 9, 3, Some(5), 128, 2, 12, 1, None, 20, "recorded", on);
    run(0, hash, 7, 4, Some(5), 128, 2, 12, 1, None, 20, "recorded", on);
    run(0, hash, 7, 3, Some(6), 128, 2, 12, 1, None, 20, "recorded", on);
    run(0, hash, 7, 3, Some(5), 96, 2, 12, 1, None, 20, "recorded", false);
    for _ in 0..2 {
        run(0, hash, 0, 3, Some(5), 128, 2, 12, 1, None, 20, "recorded", false);
    }
    for hash in ["63381c3250b287fa", "6d7fe7745ab9c6d8"] {
        run(0, hash, 7, 3, Some(5), 128, 2, 12, 1, None, 20, "recorded", false);
    }
    run(0, hash, 7, 3, Some(5), 128, 2, 16, 1, None, 20, "recorded", false);
    run(0, hash, 7, 3, Some(5), 95, 2, 12, 1, None, 20, "refused", false);
    run(0, hash, 7, 3, Some(5), 128, 2, 12, 1, None, 21, "refused", false);
    run(0, hash, 7, 3, Some(5), 128, 2, 12, 2, None, 20, "unsplit", false);
    run(0, hash, 7, 3, Some(5), 128, 2, 12, 1, Some(28), 20, "unsplit", false);
    run(0, hash, 7, 3, Some(5), 128, 1, 12, 1, None, 20, "unsplit", false);
    run(0, hash, 7, 3, None, 128, 2, 12, 1, None, 20, "unsplit", false);
    run(0, "9146291b38ea9ce1", 7, 3, Some(5), 128, 2, 12, 1, None, 20, "unsplit", false);
    assert_eq!(CREATES.load(Ordering::Relaxed), if on { 5 } else { 0 });
    if on {
        for root in 100..160 {
            run(0, hash, root, 3, Some(5), 128, 2, 12, 1, None, 20, "recorded", root < 159);
        }
        assert_eq!(CREATES.load(Ordering::Relaxed), 64);
    }
    let (calls, roots) = if on { (1, 1) } else { (8, 9) };
    println!("{mode}: {rows} rows x 8 logical dispatches, {calls} indirect + {roots} explicit constant calls per row, controls OK");
}
