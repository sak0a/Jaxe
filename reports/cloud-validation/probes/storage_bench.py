"""Generate and run two scratch-buffer microbenchmarks from Jaxe revisions. No game files."""
import argparse
import os
from pathlib import Path
import subprocess as sp
import tempfile

BENCH = r"""
use std::{cell::Cell, hint::black_box, ops::{Deref, DerefMut}, time::Instant};
type HRESULT = i32;
const E_OUTOFMEMORY: HRESULT = -1;
fn reclaim_scratch() { drop(SCRATCH_A.take()); drop(SCRATCH_B.take()); }
#[inline(never)]
fn fill(out: &mut [u8], data: &[u8]) {
    out.copy_from_slice(&data[..out.len()]);
}
fn main() {
    let sizes = match std::env::args().nth(1).unwrap().as_str() {
        "steady" => [65536,65536],
        "mixed" => [262144,1048576],
        _ => panic!(),
    };
    let src: Vec<_> = (0..sizes[1]).map(|x| (x ^ (x >> 8)) as u8).collect();
    drop(ScratchBuf::take(&SCRATCH_A,sizes[1]).unwrap());
    for i in 0..64 {
        let n=sizes[i%2];
        let mut a=ScratchBuf::take(&SCRATCH_A,n).unwrap();
        fill(black_box(&mut a),black_box(&src));
        assert_eq!(&*a, &src[..n]);
    }
    let mut remaining = 1usize << 30;
    let mut i=0;
    let start=Instant::now();
    while remaining>0 {
        let n=sizes[i%2].min(remaining);
        let mut a=ScratchBuf::take(&SCRATCH_A,black_box(n)).unwrap();
        fill(black_box(&mut a),black_box(&src));
        black_box(&*a);
        remaining-=n;
        i+=1;
    }
    println!("{}",start.elapsed().as_nanos());
}
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        dest=Path(temp)
        def binary(label):
            return dest / (label + (".exe" if os.name == "nt" else ""))
        for label,revision in zip("AB",(args.baseline,args.candidate)):
            src=sp.check_output(["git","show",revision+":crates/jaxe-hle/src/modules/dstorage.rs"],text=True)
            implementation=src[src.index("const SCRATCH_RETAIN_CAP:"):src.index("enum SourceBuf {")]
            path=dest/(label+".rs")
            path.write_text(BENCH+implementation,encoding="utf-8")
            sp.run(["rustc","--edition=2024","-Adead_code","-O",str(path),"-o",str(binary(label))],check=True)
            import hashlib
            print(label,revision,hashlib.sha256(binary(label).read_bytes()).hexdigest(),flush=True)
        for sizes in ["steady","mixed"]:
            for label in "ABBAABBA":
                ns=int(sp.check_output([str(binary(label)),sizes],text=True))
                print(sizes,label,ns,"ns",flush=True)

if __name__=="__main__":
    main()
