"""Read-only differential test of watched mirror refresh from a Jaxe checkout.

Extracts update_free, copy_stale, Journal, wrote, writes and chunk logic. Synthetic
Win32 dirty-page answers and mapped memory replace the OS and D3D12. Run with
Git and Rust 2024. Add --history for the two commits bracketing the regression.
"""

from pathlib import Path
import argparse
import os
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
GOOD = "4609561e222296532a1d05eb9fb0c53aebaed951"
BAD = "9c94a11a993eb0dceca0727288e189ba0e2201f3"
GPU = Path("crates/jaxe-gpu/src")


def read(rev, path):
    if rev:
        return sp.check_output(["git", "show", f"{rev}:{path.as_posix()}"], encoding="utf8")
    return path.read_text(encoding="utf8")


def section(source, first, after):
    start = source.index(first)
    return source[start:source.index(after, start + len(first))]


HEADER = r"""
#![allow(dead_code,unused_imports,non_snake_case)]
use std::{sync::{Mutex, atomic::{AtomicU8, AtomicUsize, AtomicBool, Ordering}}, collections::BTreeMap};
use watch::PAGE;
const START: usize = 64usize << 30;
const C: usize = 32 * PAGE;
const NOT_WATCHED: u8 = 2;
static SKIP: AtomicBool = AtomicBool::new(true);
static PASSED: AtomicUsize = AtomicUsize::new(0);
static MODE: AtomicU8 = AtomicU8::new(0);
fn cold_skip_now() -> bool { SKIP.load(Ordering::Relaxed) }
fn cold_skip_counted(_: u64, n: u64) { PASSED.fetch_add(n as usize,Ordering::Relaxed); }
mod vmcalls {
    pub enum Vm{Watch,WatchFailed}
    pub fn timed(f:impl FnOnce()->u32, _:impl FnOnce(&u32)->Vm)->u32 { f() }
    pub fn spared() {}
}
mod watch {
use super::*;
static DIRTY: Mutex<Vec<usize>> = Mutex::new(Vec::new());
fn journal()->std::sync::MutexGuard<'static,Journal>{JOURNAL.lock().unwrap()}
fn guards() {}
fn known_view(_: &(), _:usize)->bool { MODE.load(Ordering::Relaxed)==2 }
fn changed(from:usize,to:usize)->Vec<usize>{
    let mut dirty=DIRTY.lock().unwrap();
    let mut result=vec![];
    dirty.retain(|&a|{if (from..to).contains(&a){result.push(a);false}else{true}});
    result
}
pub fn last_writes(from:usize,to:usize)->(u64,Vec<u64>){
    let j=journal();
    let now=if j.kept {j.ahead_asked} else {j.asked};
    (now,(from/PAGE..to.div_ceil(PAGE)).map(|p|j.written.get(&p).copied().unwrap_or(0)).collect())
}
fn guard(from:usize,to:usize)->Option<Vec<usize>>{
    if MODE.load(Ordering::Relaxed)==3 { return None; }
    Some(changed(from,to).into_iter().map(|a|a/PAGE).collect())
}
unsafe fn GetWriteWatch(_:u32, at:*const u8, n:usize, target:*mut usize, count:&mut usize, _: &mut i32)->u32 {
    if MODE.load(Ordering::Relaxed)==3 {return 1;}
    let dirty=changed(at as usize,at as usize+n);
    assert!(dirty.len()<=*count);
    *count=dirty.len();
    unsafe { std::ptr::copy_nonoverlapping(dirty.as_ptr(),target,*count); }
    0
}
pub fn setup(mode:u8){
    MODE.store(mode,Ordering::Relaxed);
    let mut j=journal();
    j.asked=1; j.ahead_asked=1; j.written.clear(); j.kept=mode==1;
    j.ahead=if j.kept {vec![(0,usize::MAX)]} else {vec![]};
    DIRTY.lock().unwrap().clear();
    // CLEAR_MARKS
}
pub fn dirty(at:usize){
    if MODE.load(Ordering::Relaxed)==1 {wrote(at,1);}
    else { DIRTY.lock().unwrap().push(at); }
}
"""

SHADOW = r"""
}
mod finals { pub fn touches(_:usize,_:usize)->bool{false} }
mod shadow {
use super::*;
pub mod cold_skip {
const _: () = assert!(CHUNK_PAGES==32);
"""
MOCK = r"""
}
fn outside(_:usize,_:usize,_:Vec<(usize,usize)>)->Vec<(usize,usize)>{unreachable!()}
pub struct Shadow{
    pub start:u64,len:u64,watched:AtomicU8,
    pub owned:bool,pub pending:Mutex<Vec<(usize,usize)>>,pub has_pending:AtomicBool,
    pub copied:Mutex<Vec<u64>>,pub verified:Mutex<Vec<u64>>,
    pub src:Vec<u8>,pub dst:Mutex<Vec<u8>>,
    pub ranges:Mutex<Vec<(usize,usize)>>,
}
impl Shadow {
    fn update_final(&self,_:&[(usize,usize)])->Option<usize>{unreachable!()}
    pub fn new(start:usize,len:usize)->Self{
        let pages=(start+len).div_ceil(PAGE)-start/PAGE;
        Self{start:start as u64,len:len as u64,watched:AtomicU8::new(0),
          copied:Mutex::new(vec![0;pages]),verified:Mutex::new(vec![]),
          owned:false,pending:Mutex::new(vec![]),has_pending:AtomicBool::new(false),
          src:vec![0x4f;len],dst:Mutex::new(vec![0xcd;len]),ranges:Mutex::new(vec![])}
    }
    pub fn refresh(&self,lo:usize,hi:usize)->usize{
        self.ranges.lock().unwrap().clear();
        PASSED.store(0,Ordering::Relaxed);
        self.update_free(self.start as usize+lo,self.start as usize+hi)
    }
    pub fn dirty(&mut self,offset:usize){
        self.src[offset] ^= 0xff;
        watch::dirty(self.start as usize+offset);
    }
    fn copy(&self,from:usize,to:usize)->usize{
        let lo=from-self.start as usize;
        let hi=to-self.start as usize;
        assert!(lo<hi && hi<=self.src.len());
        self.ranges.lock().unwrap().push((lo,hi));
        self.dst.lock().unwrap()[lo..hi].copy_from_slice(&self.src[lo..hi]);
        hi-lo
    }
"""
CASES = r"""
}
}
use shadow::Shadow;

fn fixed_cases(mode:u8,enabled:bool,expected_bad:bool){
    SKIP.store(enabled,Ordering::Relaxed);
    watch::setup(mode);
    // Full verification takes two calls: first copy, then fresh walk.
    let mut s=Shadow::new(START,2*C);
    assert_eq!(s.refresh(0,2*C),2*C);
    assert_eq!(s.refresh(0,2*C),0);
    s.dirty(C-1);
    // The first chunk is partial. A dirty last page precedes a clean full chunk.
    let edge=s.refresh(C-PAGE,2*C);
    assert!(*s.dst.lock().unwrap()==s.src);
    let passed=PASSED.load(Ordering::Relaxed);
    let slots=s.verified.lock().unwrap().len();
    assert_eq!(edge,if expected_bad{33*PAGE}else{PAGE});
    if !expected_bad {assert!(slots<=2);if !enabled {assert_eq!(passed,0);}}
    s.dirty(C+13);
    let missed=s.refresh(C,2*C);
    assert_eq!(missed,if expected_bad{0}else{PAGE});
    assert_eq!(*s.dst.lock().unwrap()==s.src,!expected_bad);
    // An old write in a clean chunk must not strand the cursor before
    // a newer write in the partial chunk following it.
    watch::setup(mode);
    let mut s=Shadow::new(START,2*C);
    s.dirty(18);
    assert_eq!(s.refresh(0,2*C),2*C);
    assert_eq!(s.refresh(0,2*C),0);
    s.dirty(C+4);
    let cursor=s.refresh(0,C+PAGE);
    assert_eq!(cursor,if expected_bad{0}else{PAGE});
    assert_eq!(*s.dst.lock().unwrap()==s.src,!expected_bad);
    println!("source={mode} enabled={enabled} edge={edge} full={missed} after_skip={cursor} slots={slots} passed_pages={passed}");
    // All-hot control with a fresh object, and failed tracking fallback.
    watch::setup(mode);
    let mut s=Shadow::new(START,2*C);
    for page in 0..64 {s.dirty(page*PAGE);}
    assert_eq!(s.refresh(0,2*C),2*C);
    assert!(*s.dst.lock().unwrap()==s.src);
    watch::setup(3);
    let s=Shadow::new(START,2*C);
    assert_eq!(s.refresh(1,37),36);
    assert_eq!(s.refresh(C,C+2),2);
    assert_eq!(*s.ranges.lock().unwrap(),[(C,C+2)]);
}

// Compare actual copy ranges, byte counts, stamps and mapped bytes with a
// plain page walk. Share the real journal between two independently refreshed
// overlapping views. Vary page clipping and the cold-skip setting per request.
fn oracle(mode:u8) {
    watch::setup(mode);
    let mut seed=109u64;
    let mut rand=|n:usize| {
        seed=seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        (seed>>32) as usize % n
    };
    let mut mirrors=[Shadow::new(START+13,3*C-84),Shadow::new(START+C/2,3*C)];
    let mut image=mirrors.each_ref().map(|s| vec![0xcdu8;s.src.len()]);
    let mut stamps=mirrors.each_ref().map(|s|s.copied.lock().unwrap().clone());
    let mut skipped=0;
    let mut bytes=0;
    for k in 0..512 {
        let enabled=(k/11)%2==0;
        SKIP.store(enabled,Ordering::Relaxed);
        for _ in 0..rand(4) {
            let addr=START+rand(3*C+C/2);
            for s in &mut mirrors {
                if let Some(offset)=addr.checked_sub(s.start as usize)
                    && let Some(b)=s.src.get_mut(offset)
                { *b=b.wrapping_add(57); }
            }
            watch::dirty(addr);
        }
        let i=rand(2);
        let s=&mirrors[i];
        let start=s.start as usize;
        let len=s.src.len();
        let lo=rand(len);
        let hi=lo+1+rand(len-lo);
        let (lo,hi)=match k%7 {
            0..=2=>(0,len),
            3=>(START+C-start,START+2*C-start),
            4=>(lo,len),
            5=>(0,hi),
            _=>(lo,hi),
        };
        let actual=s.refresh(lo,hi);
        let passed=PASSED.load(Ordering::Relaxed);
        skipped+=passed;
        if !enabled {assert_eq!(passed,0);}
        let (from,to)=(start+lo,start+hi);
        let (now,writes)=watch::last_writes(from,to);
        let mut expected:Vec<(usize,usize)>=vec![];
        for (n,w) in writes.into_iter().enumerate(){
            let p=from/PAGE+n;
            let a=(p*PAGE).max(start)-start;
            let b=((p+1)*PAGE-start).min(len);
            let at=&mut stamps[i][p-start/PAGE];
            if *at>0 && *at>=w {continue;}
            if lo<=a && b<=hi {*at=now;}
            let (x,y)=(lo.max(a),hi.min(b));
            if let Some((_,end))=expected.last_mut() && *end==x {*end=y;}
            else {expected.push((x,y));}
            image[i][x..y].copy_from_slice(&s.src[x..y]);
        }
        assert_eq!(actual,expected.iter().map(|(x,y)| y-x).sum::<usize>());
        assert_eq!(*s.ranges.lock().unwrap(),expected);
        assert_eq!(*s.copied.lock().unwrap(),stamps[i]);
        assert!(s.verified.lock().unwrap().len()<=(start+len).div_ceil(C)-start/C);
        assert!(*s.dst.lock().unwrap()==image[i],"payload mismatch at {k}");
        bytes+=actual;
    }
    println!("source={mode} oracle=512 bytes={bytes} passed_pages={skipped}");
}

// The production update path must neither overwrite a busy byte between
// two stale runs nor lose the later refresh of a partially covered page.
fn gaps(mode:u8){
    watch::setup(mode);
    SKIP.store(true,Ordering::Relaxed);
    let mut s=Shadow::new(START,3*C);
    assert_eq!(s.update(START-10,3*C+20),3*C);
    assert_eq!(s.update(START,3*C),0);
    s.dirty(C-4);
    s.dirty(C-1);
    s.dirty(C+17);
    s.dirty(2*C+19);
    s.pending.lock().unwrap().extend([(START+C,START+C+5),(START+C-2,START+C+1)]);
    s.has_pending.store(true,Ordering::Release);
    s.ranges.lock().unwrap().clear();
    assert_eq!(s.update(START,3*C),3*PAGE-7);
    assert_eq!(*s.ranges.lock().unwrap(),[(C-PAGE,C-2),(C+5,C+PAGE),(2*C,2*C+PAGE)]);
    assert_eq!(s.dst.lock().unwrap()[C-1],0x4f);
    s.has_pending.store(false,Ordering::Release);
    assert_eq!(s.update(START,3*C),2*PAGE);
    assert!(*s.dst.lock().unwrap()==s.src);
    s.owned=true;
    s.dirty(C);
    assert_eq!(s.update(START,3*C),0);
    assert!(*s.dst.lock().unwrap()!=s.src);
}

fn main(){
    let bad=std::env::args().nth(1).as_deref()==Some("broken");
    for mode in 0..3 {
        for enabled in [false,true] { fixed_cases(mode,enabled,bad); }
        if !bad { oracle(mode); gaps(mode); }
    }
}
"""


def code(rev):
    sh = read(rev, GPU / "shadow.rs")
    w = read(rev, GPU / "watch.rs")
    journal = section(w, "pub(crate) const PAGE:", "/// Ranges of one submission")
    record = section(w, "pub(crate) fn wrote(", "/// One kernel asking")
    first = "pub(crate) fn chunk_marks_for(" if "fn chunk_marks_for(" in w else "pub(crate) fn writes("
    if "fn snapshot(" in w:
        first = "fn snapshot("
    writes = section(w, first, "/// Guarded blocks of view memory.")
    writes = writes.replace('    let _zone = jaxe_tracy::zone_fine!("write watch: writes in a range");', '')
    writes = writes.replace("    use windows_sys::Win32::System::Memory::GetWriteWatch;", "")
    header = HEADER
    if "chunk_marks:" in journal:
        header = header.replace("// CLEAR_MARKS", "j.chunk_marks.clear();")
    if rev == GOOD:
        chunks = "pub const CHUNK_PAGES:usize=32;"
    else:
        source = read(rev, GPU / "shadow/cold_skip.rs")
        chunks = section(source, "pub(crate) const CHUNK_PAGES:", "/// `JAXE_COLD_SKIP`")
    walk = section(sh, "    fn update_free(", "    /// Copies title memory `[from, to)`, cut to the buffer")
    update = section(sh, "    pub(crate) fn update(&self, address:", "    /// [`Shadow::update`] of `gaps`")
    update = update.replace('        let _zone = jaxe_tracy::zone_fine!("mirror: bring a range up to date");', '')
    return header + journal + record + writes + SHADOW + chunks + MOCK + update + walk + CASES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", action="store_true")
    parser.add_argument("--baseline-only", action="store_true")
    opt = parser.parse_args()
    revisions = [GOOD, BAD] if opt.history else []
    revisions += [BASE] if opt.baseline_only else [BASE, None]
    with TemporaryDirectory() as tmp:
        src = Path(tmp) / "probe.rs"
        exe = src.with_suffix(".exe" if os.name == "nt" else "")
        for rev in revisions:
            print(rev or "working tree", flush=True)
            src.write_text(code(rev), encoding="utf8")
            sp.run(["rustc","--edition=2024",src,"-o",exe],check=True)
            sp.run([exe, "broken" if rev in (BAD, BASE) else "correct"],check=True)


if __name__ == "__main__":
    main()
