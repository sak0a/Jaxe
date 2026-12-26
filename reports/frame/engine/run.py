"""Exercise both split clamp shaders, then replay extracted Rust recording paths."""
import hashlib
import os
from pathlib import Path
import random
import struct
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = Path('crates/jaxe-gpu/src')
BASE = 'ea616edb5ce8159b25ef49859bce68cf57e6114b'
SWITCH = 'JAXE_INDIRECT_SPLIT_BATCH'


def read(path, old):
    if old:
        return sp.check_output(['git', 'show', f'{BASE}:{SRC / path}'], cwd=ROOT, text=True)
    return (ROOT / SRC / path).read_text()


def section(source, start, end):
    pos = source.index(start)
    return source[pos:source.index(end, pos)]


def extract(work, old):
    draw = read('draw.rs', old)
    ind = read('indirect.rs', old)
    dispatch = draw[draw.index('    pub(crate) fn execute_indirect('):]
    pieces = {
        'policy': '\n'.join([
            section(ind, 'pub(crate) const MESH:', '/// Opt-in probe for hangs'),
            section(ind, 'const IN_PARTS:', '/// The check of a record'),
            section(ind, '#[derive(Clone, Copy, PartialEq, Eq, Debug)]\npub(crate) enum Bound',
                    '/// Whether the title\'s reflections run'),
            section(ind, 'fn filter_groups(', '/// Render pixels past'),
            section(ind, 'fn clamp_into_at(', '/// Records the clamp, the records written'),
        ]),
        'batch': '' if old else '#[path = "' + str(work / 'batch.rs') + '"] pub mod batch;',
        'select': section(dispatch, 'let based = if kind == DISPATCH', 'let (reads_from, at, mesh_guarded)'),
        'prepare': section(dispatch, 'let bounded = if ', '} else if kind == MESH && max != 0'),
        'issue': section(dispatch, 'if let Some(((param, dword), signature)) = &parts {',
                         '} else {\n                note_indirect(None, at);'),
    }
    template = (HERE / 'replay.rs').read_text()
    for name, value in pieces.items():
        marker = '// @' + name
        assert template.count(marker) == 1
        template = template.replace(marker, value)
    name = 'before' if old else 'after'
    (work / f'{name}.rs').write_text(template)
    sp.run(['rustc', '--edition=2024', f'{name}.rs'], cwd=work, check=True)


def fixtures():
    mask = 2**32 - 1
    limit = 2**29
    rows = [(x, 1, 1, 0) for x in
            (115200, 0, 1, 65534, 65535, 65536, 129600, 131070, 131071,
             8*65535 - 1, 8*65535, 8*65535 + 1, mask)]
    rows += [(mask, mask, mask, 0), (65536, 0, 1, 0), (65536, 1, 0, 0),
             (77777, 2, 1, 0), (65535, 2, 20, 0)]
    rows += [(115200, 1, 1, x) for x in
             (limit - 115200*64, limit - 115200*64 + 1, limit - 1, limit)]
    randomizer = random.Random(51)
    for _ in range(106):
        rows.append((randomizer.randrange(2**19), randomizer.choice([0, 1, 1, 2]),
                     randomizer.choice([0, 1, 1, 3]), randomizer.randrange(limit)))
    return rows


def reference(row, batch):
    x, y, z, budget = row
    if y > 1 or z > 1 or x > 8*65535:
        x = min(x, 65535)
    y, z = min(y, 65535), min(z, 65535)
    if x*y*z > 2**20:
        x = y = z = 0
    total = x*y*z*64 + budget
    if total > 2**29:
        x = y = z = 0
    dst = []
    for base in range(0, 8*65535, 65535):
        if batch:
            dst.append(base)
        dst.extend([max(0, min(x-base, 65535)), y, z])
    dst.extend([0x9badbabe]*(40-len(dst)))
    stats = [0]*24
    stats[0] = min(total, 2**29)
    stats[5] = int((x, y, z) != row[:3])
    stats[6] = 1
    return tuple(dst + stats)


def shaders(work):
    rows = fixtures()
    (work / 'rows').write_bytes(b''.join(struct.pack('<4I', *r) for r in rows))
    sp.run(['g++', '-std=c++17', '-O2', str(HERE / 'clamp.cpp'), '-l:libvulkan.so.1', '-o', 'clamp'],
           cwd=work, check=True)
    for name in ('base', 'default', 'batch'):
        ind = read('indirect.rs', name == 'base')
        src = ind.split('const SOURCE: &str = r#"')[1].split('"#;')[0]
        if name == 'batch':
            src = '#define SPLIT_BATCH_LAYOUT 1\n' + src
        (work / f'{name}.hlsl').write_text(src)
        dxc = ['dxc', '-T', 'cs_6_0', '-E', 'main', f'{name}.hlsl']
        sp.run(dxc + ['-Fo', f'{name}.dxil'], cwd=work, check=True)
        sp.run(['dxv', f'{name}.dxil'], cwd=work, check=True, stdout=sp.PIPE)
        sp.run(dxc + ['-spirv', '-fspv-target-env=vulkan1.2', '-fvk-t-shift', '1', '0',
                      '-fvk-u-shift', '3', '0', '-Fo', f'{name}.spv'], cwd=work, check=True)
        sp.run(['spirv-val', '--target-env', 'vulkan1.2', f'{name}.spv'], cwd=work, check=True)
        proc = sp.run(['./clamp', f'{name}.spv', 'rows', f'{name}.bin'], check=True, cwd=work,
                      text=True, capture_output=True)
        if proc.stderr or 'Validation Error' in proc.stdout:
            raise RuntimeError(proc.stderr + proc.stdout)
        outputs = list(struct.iter_unpack('<64I', (work / f'{name}.bin').read_bytes()))
        for row, output in zip(rows, outputs, strict=True):
            assert output == reference(row, name == 'batch'), (name, row, output)
        print(name, proc.stdout.strip(), len(rows), 'rows OK, SHA-256', flush=True)
        for ext in ('dxil', 'spv', 'bin'):
            data = (work / f'{name}.{ext}').read_bytes()
            if name == 'default':
                assert data == (work / f'base.{ext}').read_bytes()
            print(ext, hashlib.sha256(data).hexdigest(), flush=True)


def consume(work):
    # Compile the exact hardware-test consumer. Only accept the already
    # validated 115200 and empty rows as indirect dimension inputs.
    code = read('indirect/batch/native.rs', False).split('const CONSUMER: &str = r#"')[1].split('"#;')[0]
    (work / 'consume.hlsl').write_text(code)
    dxc = ['dxc', '-T', 'cs_6_0', '-E', 'main', 'consume.hlsl']
    sp.run(dxc + ['-Fo', 'consume.dxil'], cwd=work, check=True)
    sp.run(['dxv', 'consume.dxil'], cwd=work, check=True, stdout=sp.PIPE)
    sp.run(dxc + ['-spirv', '-fspv-target-env=vulkan1.2', '-fvk-u-shift', '3', '0',
                  '-Fo', 'consume.spv'], cwd=work, check=True)
    sp.run(['spirv-val', '--target-env', 'vulkan1.2', 'consume.spv'], cwd=work, check=True)
    packed = (work / 'batch.bin').read_bytes()
    active, empty = [list(struct.unpack_from('<32I', packed, pos)) + [101, 0] for pos in (0, 256)]
    assert active[:32] == list(reference((115200, 1, 1, 0), True)[:32])
    assert empty[:32] == list(reference((0, 1, 1, 0), True)[:32])
    cases = [active, empty, active.copy(), active.copy(), active.copy()]
    cases[2][4] -= 1
    cases[3][32] = 100
    cases[4][33] = 42
    (work / 'commands').write_bytes(b''.join(struct.pack('<34I', *r) for r in cases))
    proc = sp.run(['./clamp', 'consume.spv', 'commands', 'hits', 'consume'], cwd=work,
                  check=True, capture_output=True, text=True)
    if proc.stderr or 'Validation Error' in proc.stdout:
        raise RuntimeError(proc.stderr + proc.stdout)
    expected = [1] * 115200 + [1, 1, 0]
    repeat = expected.copy()
    repeat[65534], repeat[115199] = 2, 0
    controls = [expected, [0] * 115200 + [1, 1, 0], repeat,
                [0] * 115202 + [115202], [1] * 115200 + [0, 0, 2]]
    for want, row in zip(controls, struct.iter_unpack('<115203I', (work / 'hits').read_bytes()), strict=True):
        assert list(row) == want
    print('Five consumer cases, eight Vulkan indirect dispatches each, 115200 and empty coverage, '
          'bad base, adjacent word and reset controls matched')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / 'batch.rs').write_text(read('indirect/batch.rs', False))
        shaders(work)
        consume(work)
        for old in (True, False):
            extract(work, old)
        env = os.environ.copy()
        env.pop(SWITCH, None)
        for mode, value in [('baseline', None), ('default', None), ('off', '0'), ('invalid', 'true'),
                            ('batch', '1'), ('wine', '1'), ('no_shader', '1')]:
            arm = './before' if mode == 'baseline' else './after'
            sp.run([arm, mode], env=env if value is None else {**env, SWITCH: value},
                   cwd=work, check=True)
        # Flip the second part's base after shader validation. A check of
        # only XYZ or the first packet would incorrectly accept this.
        packed = work / 'batch.bin'
        data = bytearray(packed.read_bytes())
        data[16] ^= 1
        packed.write_bytes(data)
        extract(work, False)
        result = sp.run(['./after', 'batch'], env={**env, SWITCH: '1'}, cwd=work,
                        capture_output=True, text=True)
        assert result.returncode != 0 and '65534' in result.stderr and '65535' in result.stderr
        print('Corrupt second group base rejected')


if __name__ == '__main__':
    main()
