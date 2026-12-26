"""Audit a completed Jaxe replacement pack. Optionally rerun the Rust pack builder."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess as sp
from collections import defaultdict

source = Path('shaders/replace')
pack = Path('target/shader-replace')

def snapshot():
    return {f.relative_to(pack).as_posix():(f.stat().st_mtime_ns, sha256(f.read_bytes()).hexdigest())
            for f in pack.rglob('*.dxil')}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--builder',help='Path to the compiled apps/jaxe/build.rs, with DXC set in the environment')
    args=parser.parse_args()
    sources=list(source.rglob('*.hlsl'))
    if not sources or not pack.is_dir():
        raise SystemExit('Run from a built Jaxe checkout')
    def output(f):
        suffix = f.relative_to(source).with_suffix('.dxil')
        # lighting_variants() places history only inside the Radeon pack.
        if suffix.parent == Path('lighting-history'):
            return pack / 'radeon-lighting' / suffix
        return pack / suffix
    missing = [str(f) for f in sources if not output(f).is_file()]
    if missing:
        raise SystemExit(f'Source without a matching DXIL file: {missing}')
    parts = list(pack.rglob('*.dxil.part'))
    if parts:
        raise SystemExit(f'Unfinished outputs: {parts}')
    first=snapshot()
    for path in first:
        with (pack/path).open('rb') as binary:
            if binary.read(4) != b'DXBC':
                raise SystemExit(f'Unexpected container header: {path}')
    print(f'{len(sources)} sources, {len(first)} DXIL containers including variants.')
    groups = defaultdict(list)
    for name, (_, digest) in sorted(first.items()):
        groups[digest].append(name)
    total = sum((pack / path).stat().st_size for path in first)
    repeat = 0
    for paths in groups.values():
        if len(paths) < 2:
            continue
        data = (pack / paths[0]).read_bytes()
        if any((pack / name).read_bytes() != data for name in paths[1:]):
            raise SystemExit('Unequal files with the same digest')
        print('Byte-identical containers', *paths, 'bytes each', len(data))
        repeat += len(data) * (len(paths)-1)
    print(f'{len(groups)} unique containers. {repeat} repeated bytes of {total} total.')
    if args.builder:
        sp.run([args.builder],check=True,stdout=sp.DEVNULL)
        second=snapshot()
        changed = sorted(k for k in first.keys() | second.keys() if first.get(k)!=second.get(k))
        if changed:
            raise SystemExit(f'Output changed on an unchanged warm build: {changed}')
        print(f'Warm build preserved all {len(first)} DXIL hashes and modification times.')

if __name__ == '__main__':
    main()
