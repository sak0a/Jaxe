"""Interpret just the straight-line dword path in DXC's dump of Jaxe's generated DXIL."""
import operator
import re
import subprocess as sp


class AliasedStore(ValueError):
    pass


BINARY = {"add": operator.add, "sub": operator.sub, "mul": operator.mul,
          "and": operator.and_, "or": operator.or_, "xor": operator.xor,
          "shl": operator.lshift, "lshr": operator.rshift}
MASK = 0xffffffff


def read(work):
    sp.run(["dxv", "host.dxil"], cwd=work, check=True, capture_output=True)
    text = sp.check_output(["dxc", "-dumpbin", "host.dxil"], cwd=work, text=True)
    if "NumThreads=(64,1,1)" not in text:
        raise ValueError("DXIL group shape")
    body = text.split("define void @main() {")[1].split("\n}")[0]
    ops = []
    for raw in body.strip().splitlines():
        line = raw.strip().split(";")[0].strip()
        if line == "ret void":
            break
        value, sep, rhs = line.partition(" = ")
        name = value if sep else None
        expr = rhs if sep else line
        op = expr.split()[0]
        if op == "call":
            op = expr.split("@dx.op.")[1].split("(")[0]
            expr = expr.split("(", 1)[1].rstrip(")")
        if op == "icmp":
            op = "icmp_" + expr.split()[1]
        if op == "bitcast" and not expr.endswith(" to i32"):
            raise ValueError(expr)
        # All arguments in this subset are SSA names or scalar constants.
        args = re.findall(r"(?<!\S)(%[0-9]+|-?[0-9]+|false|undef)(?=,| |$)", expr)
        args = tuple(x if x.startswith("%") else None if x == "undef" else
                     0 if x == "false" else int(x) & MASK for x in args)
        ops.append((name, op, args))
    if sum(op == "rawBufferStore.i32" for _, op, _ in ops) != 1:
        raise ValueError("Expected one raw store")
    return ops


def dispatch(ops, data):
    # Dword 0 of user data is the table's byte offset in guest units.
    # Slot 3 has descriptor 11 and slot 4 has descriptor 19. Use distinct,
    # nonzero rebasing offsets to test the emitted address calculations.
    table = {3*4: 11, 4*4: 19}
    offsets = {11*4: 20, 19*4: 36}
    observed = []
    uniform = {}
    for i, x in enumerate(data):
        regs = {}
        for name, op, args in ops:
            a = tuple(regs[v] if isinstance(v, str) else v for v in args)
            if op in BINARY:
                if op in ("shl", "lshr") and a[1] >= 32:
                    raise ValueError("undefined DXIL shift")
                r = BINARY[op](*a) & MASK
            elif op == "icmp_ne": r = a[0] != a[1]
            elif op == "icmp_ult": r = a[0] < a[1]
            elif op == "select": r = a[1] if a[0] else a[2]
            elif op == "extractvalue": r = a[0][a[1]]
            elif op == "bitcast": r, = a
            elif op == "groupId.i32" and a == (94, 0): r = i // 64
            elif op == "threadIdInGroup.i32" and a == (95, 0): r = i % 64
            elif op == "binary.i32" and a[0] == 40: r = min(a[1:])
            elif op == "createHandleFromBinding" and a[0] == 217 and a[1] == a[2] == a[5]:
                r = ("binding", a[1], a[3], a[4])
            elif op == "createHandleFromHeap" and a[0] == 218 and a[2:] == (0, 0):
                r = ("heap", a[1])
            elif op == "annotateHandle" and a[0] == 216:
                r = a[1]
                if r == ("heap", 11) and a[2] == 4107:
                    raise AliasedStore("Source slot used as output")
                if r[0] == "heap" and a[2] != {11: 11, 19: 4107}[r[1]]:
                    raise ValueError("Unexpected view type")
            elif op == "cbufferLoadLegacy.i32" and a == (59, ("binding", 0, 0, 2), 0):
                r = (3*32, 0, 0, 0)
            elif op == "waveReadLaneFirst.f32" and a[0] == 118:
                if uniform.setdefault(name, a[1]) != a[1]:
                    raise ValueError("Nonuniform descriptor")
                r = a[1]
            elif op == "rawBufferLoad.f32" and a[0] == 139 and a[3:] == (None, 1, 4):
                if a[1] == ("binding", 252, 1, 0):
                    r = (table[a[2]],)
                elif a[1] == ("binding", 253, 1, 0):
                    r = (offsets[a[2]],)
                elif a[1] == ("heap", 11) and a[2] == 4*i+20:
                    r = (x,)
                else:
                    raise ValueError(f"Unexpected DXIL read {a}")
            elif op == "rawBufferStore.i32" and a[:4] == (140, ("heap",19), 4*i+36, None):
                if a[5:] != (None, None, None, 1, 4):
                    raise ValueError("Store width")
                observed.append(a[4])
                continue
            else:
                raise ValueError((op, a))
            regs[name] = r
    return observed
