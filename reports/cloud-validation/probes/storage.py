"""Replay the DirectStorage scratch tests against both implementations with the same tests."""
from pathlib import Path
import shutil
import subprocess as sp
import tempfile

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
FILE = Path("crates/jaxe-hle/src/modules/dstorage.rs")
PRELUDE = """
#![allow(dead_code, non_snake_case)]
use std::{cell::Cell, ffi::{c_void, c_char}, ops::{Deref,DerefMut}};
type HRESULT=i32;
const E_INVALIDARG:i32=0x80070057u32 as i32;
fn fail(_: &Request, hr: HRESULT,_:&str)->HRESULT {hr}
mod store { pub fn reclaim(){} }
fn read_into(_: &Request,_:&mut [u8])->Result<(),i32> {unreachable!()}
fn inflate(source:&[u8],out:&mut [u8])->Result<usize,i32>{inflate_into(source,out)}
"""

def slice_of(s, start, end):
    at = s.index(start)
    return s[at:s.index(end, at)]

def fixture(src, head):
    return "".join((
        PRELUDE,
        slice_of(src, 'const E_OUTOFMEMORY:', 'type Out = '),
        slice_of(src, 'fn from_win32(', '// The factory.'),
        slice_of(src, 'struct Request {','impl Request {'),
        slice_of(src, 'const ZLIB: u64', 'enum Command {'),
        slice_of(src, 'const SCRATCH_RETAIN_CAP:', '/// The last stage into'),
        slice_of(src, 'fn inflate_into(', '/// The BCPack format'),
        'fn read_source(request:&Request)->Result<SourceBuf,i32>{\n',
        slice_of(src, '    let size = request.source_size as usize;\n    if request.options', '/// Fills `out`'),
        slice_of(src, 'fn reclaim_scratch()', '/// Runs `fill`'),
        slice_of(head, '#[cfg(test)]\nmod queue_tests {', '    #[test]\n    fn only_slack'),
        slice_of(head, '    #[test]\n    fn resource_retry_resumes','    #[test]\n    fn storage_worker_budget'),
        '}\n',
    ))

def main():
    before = sp.check_output(['git', 'show', f'{BASE}:{FILE.as_posix()}'], encoding='utf8')
    head = FILE.read_text(encoding="utf8")
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp)
        for file in ("Cargo.toml", "Cargo.lock"):
            shutil.copyfile(Path(__file__).with_name("storage") / file, dest / file)
        (dest / "src").mkdir()
        for candidate, source in enumerate((before,head)):
            (dest/'src/lib.rs').write_text(fixture(source, head), encoding='utf8')
            p = sp.run(['cargo','test','--lib','--locked'], cwd=dest, text=True, stdout=sp.PIPE)
            print("Candidate" if candidate else "Base (one intentional failure)", p.stdout)
            if candidate:
                p.check_returncode()
                if "4 passed; 0 failed" not in p.stdout:
                    raise SystemExit("Expected all four candidate tests to pass.")
            else:
                expected = ("3 passed; 1 failed",
                            "scratch_reuses_initialized_bytes_but_bounds_every_read ... FAILED",
                            "b == 0xa5")
                if not p.returncode or not all(text in p.stdout for text in expected):
                    raise SystemExit("The baseline did not reproduce the expected failure.")

if __name__ == "__main__":
    main()
