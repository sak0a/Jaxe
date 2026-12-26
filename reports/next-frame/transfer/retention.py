"""Counterexamples and controls for the earlier direct-upload, mip and scratch PRs.

Run in a Git clone with the named commits. --zlib must point at zlib-rs 0.6.8
built by the same rustc, e.g. in target/debug/deps. No hardware or title data.
"""
import argparse
import ast
import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory
import zlib

BASE = 'ea616edb5ce8159b25ef49859bce68cf57e6114b'
UPLOAD = 'e53a96dc810bd111b8a1b76ea63835294beb47b2'
MIPS = '7df18eb1b27d0d8ab33208e226be4e3d3295e070'
STORAGE = '8a65be6dd3de78df5e2ede039cc252fe5eb6cac4'
KIT = 'dd44c6c01f118bd985fb0bfcb5d4a4f18abb86c4'
GPU = 'crates/jaxe-gpu/src/'


def read(rev, path):
    return sp.check_output(['git', 'show', f'{rev}:{path}'], encoding='utf8')


def header(name, literal='HEADER'):
    # Reuse the previous report's stub definitions, without importing its runners.
    code = read(KIT, f'reports/cloud-validation/probes/{name}.py')
    return next(ast.literal_eval(node.value) for node in ast.parse(code).body
                if isinstance(node, ast.Assign) and node.targets[0].id == literal)


def section(src, first, end):
    start = src.index(first)
    return src[start:src.index(end, start + len(first))]


UPLOAD_TEST = r"""
const FAULTED: usize=99;
static MODE: AtomicUsize = AtomicUsize::new(0);
static BYTES: AtomicUsize = AtomicUsize::new(0);
mod safecopy {
    use super::*;
    pub fn copy_known(src:*const u8,dst:*mut u8,n:usize)->bool {
        BYTES.fetch_add(n,Ordering::Relaxed);
        let ok=MODE.load(Ordering::Relaxed)==0;
        // Simulate a partially written span on the fault path.
        unsafe {std::ptr::copy_nonoverlapping(src,dst,if ok {n} else {n/2})};
        ok
    }
}
mod host {
    use super::*;
    pub fn read_title(src:*const u8,dst:&mut[u8])->bool {
        if MODE.load(Ordering::Relaxed)==2 {return false;}
        unsafe {std::ptr::copy_nonoverlapping(src,dst.as_mut_ptr(),dst.len())};
        true
    }
}
fn main(){
    const P:usize=65536;
    let n=256*P+43;
    let src=(0..n).map(|i|(1+i%251) as u8).collect::<Vec<_>>();
    let mut dst=vec![0; n+2];
    let base=dst.as_mut_ptr() as usize+1;
    let hs=src.as_ptr() as usize;
    RANGE[0].store(hs as u64,Ordering::Release);
    RANGE[1].store((hs+n) as u64,Ordering::Release);
    let skip=[(7,23),(P-4,P+13),(255*P+30,255*P+48)];
    *CARDS_OWN.write()=skip.iter().map(|(a,b)|(hs+a,hs+b)).collect();
    for mode in 0..3 {
        MODE.store(mode,Ordering::Relaxed);
        BYTES.store(0,Ordering::Relaxed);
        for (a,b) in [(0,n),(P-25,P+50),(7,23),(24,24),(256*P-3,n)]{
            dst.fill(0xfd);
            let before=BYTES.load(Ordering::Relaxed);
            written_direct(hs+a,hs+b,Event::WriteBack,base);
            let mut count=0;
            for i in 0..n {
                let owned=skip.iter().any(|&(x,y)|(x..y).contains(&i));
                let expected=if (a..b).contains(&i)&&!owned {
                    count+=1;
                    if mode==2{0}else{src[i]}
                }else{0xfd};
                assert_eq!(dst[i+1],expected);
            }
            assert_eq!((dst[0],dst[n+1]),(0xfd,0xfd));
            assert_eq!(BYTES.load(Ordering::Relaxed)-before,count);
        }
        println!("upload mode={mode} logical bytes={}",BYTES.load(Ordering::Relaxed));
    }
}
"""


def upload(folder, rev):
    s = read(rev, GPU+'heapfeed.rs')
    (folder/'readers.rs').write_text(read(rev, GPU+'readers.rs'), encoding='utf8')
    code = header('uploads').split('fn take(')[0]
    code += section(s, '#[derive(Clone, Copy, Debug, PartialEq, Eq)]\npub enum Event',
                    '#[cfg(feature = "diagnostics")]')
    code += section(s, 'static RANGE:', '/// Whether copies are queued')
    code += section(s, 'static CARDS_OWN:', ';\n\n') + ';\n'
    if rev == BASE:
        code += 'use std::sync::Mutex;\n'
        code += section(s, 'fn outside(', '/// These bytes of title memory')
        code += section(s, 'const STRIPE_COUNT:', 'fn fill_direct(')
    else:
        (folder/'ranges.rs').write_text(read(rev, GPU+'heapfeed/ranges.rs'), encoding='utf8')
        code += 'mod ranges;use ranges::{outside,direct_write};\n'
    code += section(s, 'fn take(', 'impl Feed {')
    code += section(s, 'fn written_direct(', '\n}') + '\n}\n'
    return code + UPLOAD_TEST


MIP_TEST = r"""
fn main(){
    // Prime each budget state, then cycle one texture within a single frame.
    for (k,good) in [false,true].into_iter().enumerate(){
        frame::N.store((k+1) as u64,Relaxed);
        GOOD.store(good,Relaxed);
        let mut store=Store::default();
        let mut misses=0;
        let mut materialized=0;
        let mut live=vec![];
        for i in 0..129 {
            let name=Name{first:if i==0 {0} else {1}};
            let h=if let Some((h,_))=store.find(name,&[0;14],0){h}else{
                let h=Arc::new(Hosted{bound_at:AtomicU64::new(0),data:vec![0xa5;65536]});
                assert!(store.enter(name,[0;14],&h,None));
                if i>0 {misses+=1;materialized+=h.data.len();}
                h
            };
            assert!(h.data.iter().all(|&b| b==0xa5));
            // Extra handles show that dropping the cache entry need not free the backing.
            if i>0 {live.push(h.clone());}
            store.release(name,&h);
        }
        assert_eq!(misses,if cfg!(candidate)&&!good{128}else{1});
        assert_eq!(materialized,misses*65536);
        assert!(live.iter().all(|h|h.data[77]==0xa5));
        println!("mip budget={good} misses={misses}/128 synthetic backing bytes={materialized} kept={}",store.kept.len());
    }
}
"""


def mips(folder, rev):
    s = read(rev, GPU+'mips.rs')
    code = header('mips').replace('struct Hosted {','struct Hosted { data:Vec<u8>,')
    code += ''.join(f'const {c}:usize=0;\n' for c in header('mips','COUNTERS').split())
    code += section(s,'const GOING_FRAMES:', '/// The bytes of the kept textures (')
    code += section(s,'fn kept_limit(', '/// `JAXE_KEPT_MIPS_MB=<n>`')
    return code + MIP_TEST


STORAGE_TEST = r"""
thread_local! {static RETRIES: Cell<usize> = const {Cell::new(0)};}
fn read_into(req:&Request,out:&mut [u8])->Result<(),i32> {
    let source=unsafe{&*req.source.cast::<Vec<u8>>()};
    read_exact_with(out,req.offset,|dst,offset| {
        if offset==req.offset+3 && RETRIES.get()!=0 {
            RETRIES.set(RETRIES.get()-1);
            return Err(std::io::Error::from_raw_os_error(1450));
        }
        let bytes=source.get(offset as usize..).unwrap_or_default();
        let n=bytes.len().min(dst.len()).min(3);
        dst[..n].copy_from_slice(&bytes[..n]);
        Ok(n)
    },reclaim_scratch)
}
fn main(){
    let cases:&[(usize,&[u8])]=&[CASES];
    let mut count=0;
    for &(n,compressed) in cases {
        let expected=(0..n).map(|i|(i%193) as u8).collect::<Vec<_>>();
        let mut file=vec![0x1b;7];
        file.extend_from_slice(compressed);
        let mut req=Request{options:ZLIB|(1<<1),destination:std::ptr::null_mut(),
            _page_offset:0,destination_size:0,source:std::ptr::from_ref(&file).cast(),offset:7,
            source_size:compressed.len() as u32,intermediate_size:n as u32,tag:0,name:std::ptr::null()};
        for cap in [n,n+1,65537,n.saturating_sub(1)] {
            SCRATCH_A.set(vec![0xa5;65536]);
            SCRATCH_B.set(vec![0x5a;65664]);
            req.intermediate_size=cap as u32;
            req.source_size+=1;
            assert!(matches!(unpacked_source(&req,1),Err(END_OF_FILE)));
            req.source_size-=2;
            assert!(matches!(unpacked_source(&req,1),Err(INVALID_DATA)));
            req.source_size+=1;
            RETRIES.set(2);
            let failure=from_win32(&std::io::Error::from_raw_os_error(1450));
            assert!(matches!(unpacked_source(&req,1),Err(hr) if hr==failure));
            assert_eq!(RETRIES.get(),0);
            RETRIES.set(1);
            if cap<n {assert!(matches!(unpacked_source(&req,1),Err(INVALID_DATA)));}
            else {assert_eq!(&*unpacked_source(&req,1).unwrap(),expected);}
            assert_eq!(RETRIES.get(),0);
            let nested=read_source(&req).unwrap();
            let other=read_source(&req).unwrap();
            assert_eq!(&*other,compressed);
            assert_eq!(&*nested,compressed);
            count+=1;
        }
    }
    assert!(matches!(read_exact_with(&mut [0;2],u64::MAX,|_,_|Ok(1),||{}),Err(E_INVALIDARG)));
    assert!(matches!(ScratchBuf::take(&SCRATCH_A,usize::MAX),Err(E_OUTOFMEMORY)));
    println!("scratch {count} poisoned size pairs, partial EOF, malformed input, transient and persistent retry, nested reads, offset and capacity overflow");
}
"""


def storage(folder, rev):
    s = read(rev,'crates/jaxe-hle/src/modules/dstorage.rs')
    code = header('storage','PRELUDE').replace(
        'fn read_into(_: &Request,_:&mut [u8])->Result<(),i32> {unreachable!()}','')
    for a,b in [('const E_OUTOFMEMORY:', 'type Out = '),
                ('fn from_win32(', '// The factory.'),
                ('struct Request {','impl Request {'),
                ('const ZLIB: u64','enum Command {'),
                ('const SCRATCH_RETAIN_CAP:', '/// The last stage into'),
                ('fn inflate_into(', '/// The BCPack format')]:
        code += section(s,a,b)
    code += 'fn read_source(request:&Request)->Result<SourceBuf,i32>{\n'
    code += section(s,'    let size = request.source_size as usize;\n    if request.options','/// Fills `out`')
    code += section(s,'fn reclaim_scratch()', '/// Runs `fill`')
    code = code.replace('tracing::debug!(?other, "dstorage: zlib stream");','let _=other;')
    code = code.replace('use windows_sys::Win32::Foundation::ERROR_NO_SYSTEM_RESOURCES;',
                        'const ERROR_NO_SYSTEM_RESOURCES:u32=1450;')
    cases = []
    for n in (65536,0,1,257,2,32769,255,7,1,31,4096,0):
        data = zlib.compress(bytes(i%193 for i in range(n)))
        cases.append(f'({n},&{list(data)})')
    return code + STORAGE_TEST.replace('CASES',','.join(cases))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--zlib', type=Path, required=True)
    zlib_path = cli.parse_args().zlib.resolve(strict=True)
    for fixture, head in [(upload,UPLOAD), (mips,MIPS), (storage,STORAGE)]:
        for rev in (BASE,head):
            with TemporaryDirectory() as temp:
                folder = Path(temp)
                src = folder/'check.rs'
                src.write_text(fixture(folder,rev),encoding='utf8')
                exe = folder/('check.exe' if os.name=='nt' else 'check')
                opts = [] if rev == BASE else ['--cfg','candidate']
                if fixture is storage:
                    opts += ['--extern',f'zlib_rs={zlib_path}', '-L',f'dependency={zlib_path.parent}']
                print(fixture.__name__, rev, flush=True)
                sp.run(['rustc','--edition=2024','-O',*opts,src,'-o',exe],check=True)
                sp.run([exe],check=True)


if __name__ == '__main__':
    main()
