"""Small synthetic compute programs. Python models the source operations before encoding."""
import ctypes as ct
import random
import struct
import zlib


OPCODES = {
    "v_mul_u32_u24": 0x0b, "v_lshrrev_b32": 0x16, "v_lshlrev_b32": 0x1a,
    "v_and_b32": 0x1b, "v_or_b32": 0x1c, "v_xor_b32": 0x1d,
    "v_add_nc_u32": 0x25, "v_sub_nc_u32": 0x26, "v_subrev_nc_u32": 0x27,
}
MASK = (1 << 32) - 1
PREFIX = [0x8f028801, 0xbe810380, 0xf4080100, 0xfa000000, 0xf4080200,
          0xfa000020, 0xbf8c0000, 0x34020082, 0xe0301000, 0x02010201, 0xbf8c0000]


def words(values):
    return struct.pack(f"<{len(values)}I", *values)


def encode(ops, result):
    """An operation is (mnemonic, destination VGPR, constant or vN, right VGPR)."""
    code = PREFIX.copy()
    for name, dst, x, y in ops:
        if isinstance(x, str):
            a = 256 + int(x[1:])
        elif -16 <= x <= 64:
            a = 128 + x if x >= 0 else 192 - x
        else:
            a = 255
        code.append(OPCODES[name] << 25 | dst << 17 | y << 9 | a)
        if a == 255:
            code.append(x & MASK)
    return code + [0xe0701000, 0x02020001 | result << 8, 0xbf810000]


def reference(ops, result, lane, data):
    reg = {0: lane, 2: data}
    for name, dst, x, y in ops:
        a = reg[int(x[1:])] if isinstance(x, str) else x & MASK
        b = reg[y]
        match name:
            case "v_mul_u32_u24": r = (a % (1 << 24)) * (b % (1 << 24))
            case "v_lshlrev_b32": r = b << (a % 32)
            case "v_lshrrev_b32": r = b >> (a % 32)
            case "v_and_b32": r = a & b
            case "v_or_b32": r = a | b
            case "v_xor_b32": r = a ^ b
            case "v_add_nc_u32": r = a + b
            case "v_sub_nc_u32": r = a - b
            case "v_subrev_nc_u32": r = b - a
            case _: raise ValueError(name)
        reg[dst] = r % (1 << 32)
    return reg[result]


def cases():
    yield "copy", [], 2
    yield "wrap", [("v_add_nc_u32", 2, 1, 2)], 2
    yield "shift", [
        ("v_lshrrev_b32", 4, "v0", 2), ("v_lshlrev_b32", 5, "v2", 0),
        ("v_xor_b32", 4, "v4", 5), ("v_or_b32", 15, 0x80000000, 4)], 15
    yield "difference", [
        ("v_sub_nc_u32", 3, -16, 2), ("v_subrev_nc_u32", 4, "v0", 3),
        ("v_and_b32", 2, 0xa55a55aa, 4), ("v_add_nc_u32", 10, "v3", 2)], 10
    yield "product", [
        ("v_mul_u32_u24", 3, 0xfffffff1, 2), ("v_mul_u32_u24", 4, "v2", 3),
        ("v_subrev_nc_u32", 2, "v4", 2)], 2
    # Deep mixed chains repeatedly overwrite physical registers.
    for seed in [97, 541]:
        rng = random.Random(seed)
        ops = []
        src = 2
        for _ in range(16):
            dst = rng.randrange(2, 16)
            name = rng.choice(["v_xor_b32", "v_add_nc_u32", "v_sub_nc_u32"])
            a = rng.choice(["v0", rng.getrandbits(32), -1, 64])
            ops.append((name, dst, a, src))
            src = dst
        yield f"chain{seed}", ops, src


def stream(n):
    rng = random.Random(n)
    base = [0, 1, 31, 32, 33, 63, 64, 0x7fffffff, 0x80000000, MASK, 1 << 24, (1 << 24)-1]
    return base + [rng.getrandbits(32) for _ in range(n - len(base))]


def carrier(code, width, *, threads=64, rsrc=0x82, vgprs=16, root=3, access=3,
            offset=8, stride=8, kind=5, data_width=4):
    """Synthetic DXBC following Jaxe's native.rs layout. No compiled game assets."""
    payload = bytearray(0x140)
    put = lambda fmt, at, *v: struct.pack_into("<"+fmt, payload, at, *v)
    put("Q", 0, 6)
    for slot in [8, 16, 24, 32, 40, 48, 72]:
        put("Q", slot, 0xdeadbeefdeadbeef)
    record = 0x70
    put("Q", 0x60, record)
    put("QQ", record, len(payload), len(code)*4)
    put("I", record+0x14, 32 if width == 32 else 0)
    put("QQII", record+0x28, 0x100, 0x114, 1, 2)
    put("I", record+0x50, vgprs | 12 << 20)
    put("4I", record+0x54+0x24, rsrc, threads, 1, 1)
    put("4I2B", 0x100, root, 0, 1, 0, 0, 0)
    for i, (resource, dword) in enumerate([(0, 0), (access, offset)]):
        put("BB2x3I3B", 0x114+20*i, resource, 3, dword, 0, stride, data_width, 0, 0)
    payload += words(code)
    raw = struct.pack("<4sIQ", b"FSSM", 0x101, len(payload)) + payload
    packed = zlib.compress(raw)
    blob = struct.pack("<4sIQQ", b"XBCH", 3, len(packed), len(raw)) + packed
    stub = b"BC\xc0\xde"
    data = struct.pack("<4sIIIII", b"XDAT", 1, 0x24, 13, 48+len(stub), len(blob)) + stub + blob
    data += bytes(-len(data) % 4)
    part = struct.pack("<II4sIII", kind << 16 | 0x66, 6+len(data)//4, b"DXIL", 0x106,
                       40, len(stub)) + data
    return struct.pack("<4s16xIIII4sI", b"DXBC", 1, len(part)+44, 1, 36,
                       b"DXIL", len(part)) + part


def rejected():
    good = encode([("v_add_nc_u32", 2, 1, 2)], 2)
    for key, value in dict(kind=0, rsrc=0x80, threads=32, vgprs=2, root=1, offset=0,
                           access=0, stride=4, data_width=8).items():
        yield key, carrier(good, 32, **{key: value})
    yield "wave", carrier(good, 64)
    yield "truncated", carrier(good, 32)[:-1]
    for name, pos, value in [
        ("group offset", 0, 0x8f028701), ("descriptor alias", 5, 0xfa000000),
        ("missing wait", 10, 0xbf800000), ("indexed", 8, good[8] | 0x2000),
        ("atomic", -3, 0xe0c01000), ("misaligned", -3, good[-3]+1),
        ("store to source", -2, 0x02010201), ("no terminal", -1, 0xbf800000),
        ("branch", 11, 0xbf820000), ("scalar input", 11, 0x4a040401),
        ("floating point", 11, 0x06040481), ("mask write", 11, 0xbefe0380),
        ("undefined VGPR", 11, 0x4a041e81), ("overwrite address", 11, 0x4a020481),
    ]:
        code = good.copy()
        code[pos] = value
        yield name, carrier(code, 32)
    yield "unreachable tail", carrier(good+[0xbf810000], 32)


def llvm_decode(library, code, ops):
    """Second decoder using the LLVM C disassembler API on the guest bytes."""
    lib = ct.CDLL(library)
    for suffix in ("TargetInfo", "Target", "TargetMC", "Disassembler"):
        getattr(lib, "LLVMInitializeAMDGPU"+suffix)()
    lib.LLVMCreateDisasmCPU.restype = ct.c_void_p
    ctx = ct.c_void_p(lib.LLVMCreateDisasmCPU(b"amdgcn-amd-amdhsa", b"gfx1030", None, 0, None, None))
    if not ctx:
        raise ValueError("AMDGPU disassembler unavailable")
    try:
        data = words(code)
        at, decoded = 0, []
        while at < len(data):
            out = ct.create_string_buffer(512)
            step = lib.LLVMDisasmInstruction(ctx, data[at:], ct.c_uint64(len(data)-at),
                                            ct.c_uint64(at), out, 512)
            if step <= 0:
                raise ValueError(f"unrecognized word at {at}")
            decoded.append(out.value.decode().strip())
            at += step
    finally:
        lib.LLVMDisasmDispose(ctx)
    expect = ["s_lshl_b32", "s_mov_b32", "s_load_dwordx4", "s_load_dwordx4", "s_waitcnt",
              "v_lshlrev_b32", "buffer_load_dword", "s_waitcnt",
              *(op[0] for op in ops), "buffer_store_dword", "s_endpgm"]
    if [d.split()[0].removesuffix("_e32") for d in decoded] != expect:
        raise ValueError(decoded)
    return decoded
