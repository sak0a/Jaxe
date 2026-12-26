//! Research-only direct SPIR-V lowering of a closed GFX10 compute subset.
//! Consumes only the synthetic fixtures in this directory. No driver calls.
use jaxe_shader::{
    Container, DxilProgram, FourCC, HwStage, ShaderKind,
    gfx10::{self, Encoding, Fields, Operand},
    ir::{self, Exit, Inst, Reg, Value},
    native::{ComputeIo, NativeProgram, ResourceType, RootParam, RootType, StageIo, UsedResource},
    native_programs,
    resource::{self, Address, Descriptor, Role, Source},
};
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt::Write,
};

type Check<T> = Result<T, &'static str>;

fn require(ok: bool, reason: &'static str) -> Check<()> {
    if ok { Ok(()) } else { Err(reason) }
}

fn program(bytes: &[u8], wave: u32) -> Check<NativeProgram> {
    let c = Container::parse(bytes).map_err(|_| "container")?;
    require(c.size == bytes.len() && c.parts.len() == 1, "parts")?;
    let part = c.part(FourCC::DXIL).ok_or("part")?.data;
    let dx = DxilProgram::parse(part).map_err(|_| "DXIL")?;
    require(
        dx.kind == ShaderKind::Compute && dx.xbox_extras().xdat && dx.bitcode == b"BC\xc0\xde",
        "guest kind or layout",
    )?;
    let mut programs = native_programs(part).map_err(|_| "native table")?;
    require(programs.len() == 1, "program count")?;
    let p = programs.pop().ok_or("program")?;
    require(
        p.stage == HwStage::Cs
            && p.io
                == StageIo::Cs(ComputeIo {
                    // One user SGPR s0, system group ID X in s1 and local ID X in v0.
                    rsrc2: 0x82,
                    threads: [64, 1, 1],
                })
            && p.vgprs == 16,
        "compute metadata",
    )?;
    require(wave == if p.wave64 { 64 } else { 32 }, "guest wave")?;
    require(
        p.layout
            == [RootParam {
                root: RootType::Table,
                table_offset_dwords: 0,
                sgprs: 1,
                base_register: 0,
                user_data: 0,
                slot: 0,
            }],
        "root layout",
    )?;
    let binding = |kind, table_offset_dwords| UsedResource {
        kind,
        root: RootType::Table,
        table_offset_dwords,
        lower_bound: 0,
        stride: 8,
        dwords: 4,
        user_data: 0,
        slot: 0,
    };
    require(
        p.used == [binding(ResourceType::Srv, 0), binding(ResourceType::Uav, 8)],
        "resource metadata",
    )?;
    Ok(p)
}

// Full active waves, no branches, scalar changes beyond this address prologue,
// LDS, dependent aliases or wave operations. The IR removes waits, so validate
// them and the complete byte coverage in the decoded stream *before* building SSA.
fn shape(p: &NativeProgram) -> Check<Vec<gfx10::Instruction>> {
    require((56..=320).contains(&p.code.len()), "code size")?;
    let raw = gfx10::decode(&p.code).map_err(|_| "decode")?;
    let start: &[&[u32]] = &[
        &[0x8f028801],             // s2 = group.x << 8
        &[0xbe810380],             // s1 = 0, synthetic low-address table
        &[0xf4080100, 0xfa000000], // s[4:7] = table[0]
        &[0xf4080200, 0xfa000020], // s[8:11] = table[1]
        &[0xbf8c0000],             // wait for descriptors
        &[0x34020082],             // v1 = local.x << 2
        &[0xe0301000, 0x02010201], // v2 = buffer_load_dword v1, s[4:7], s2 offen
        &[0xbf8c0000],             // wait for the load
    ];
    require((10..=42).contains(&raw.len()), "instruction count")?;
    for (inst, expected) in raw.iter().zip(start) {
        require(
            inst.words.as_slice() == *expected,
            "address or wait contract",
        )?;
    }
    let last = raw.len() - 1;
    let mut at = 0;
    for inst in &raw {
        require(inst.offset == at, "control flow")?;
        at += inst.words.len() * 4;
    }
    require(
        at == p.code.len() && raw[last].words == [0xbf810000],
        "terminal",
    )?;
    let words = &raw[last - 1].words;
    require(
        words.len() == 2 && words[0] == 0xe0701000 && words[1] & 0xffff00ff == 0x02020001,
        "store shape",
    )?;
    for inst in &raw[8..last - 1] {
        require(
            inst.encoding == Encoding::Vop2
                && matches!(
                    inst.name(),
                    Some(
                        "v_add_nc_u32"
                            | "v_sub_nc_u32"
                            | "v_subrev_nc_u32"
                            | "v_xor_b32"
                            | "v_or_b32"
                            | "v_and_b32"
                            | "v_lshlrev_b32"
                            | "v_lshrrev_b32"
                            | "v_mul_u32_u24"
                    )
                ),
            "operation",
        )?;
    }
    Ok(raw)
}

#[derive(Default)]
struct Lower {
    code: String,
    constants: BTreeSet<u32>,
    ids: BTreeMap<Value, String>,
    next: usize,
}

impl Lower {
    fn constant(&mut self, n: u32) -> String {
        self.constants.insert(n);
        format!("%c{n}")
    }

    fn emit(&mut self, op: &str, a: &str, b: &str) -> String {
        self.next += 1;
        let id = format!("%v{}", self.next);
        writeln!(self.code, "{id} = {op} %uint {a} {b}").unwrap();
        id
    }

    fn operand(&mut self, inst: &Inst, operand: Operand) -> Check<String> {
        match operand {
            Operand::Const(n @ 128..=192) => Ok(self.constant(u32::from(n - 128))),
            Operand::Const(n @ 193..=208) => Ok(self.constant(u32::from(n - 192).wrapping_neg())),
            Operand::Literal(n) => Ok(self.constant(n)),
            Operand::Vector { reg, dwords: 1 } if reg < 16 => {
                let id = inst.read(Reg::V(reg)).ok_or("missing SSA read")?;
                self.ids
                    .get(&id)
                    .cloned()
                    .ok_or("uninitialized or reserved VGPR")
            }
            _ => Err("operand"),
        }
    }

    fn alu(&mut self, inst: &Inst) -> Check<()> {
        let Fields::Valu(v) = &inst.fields else {
            return Err("VALU shape");
        };
        let Some(Operand::Vector {
            reg: dst @ 2..=15,
            dwords: 1,
        }) = v.dst
        else {
            return Err("destination");
        };
        require(
            v.sdwa.is_none()
                && v.dpp.is_none()
                && v.carry.is_none()
                && v.neg == 0
                && v.abs == 0
                && !v.clamp
                && v.omod == 0
                && v.opsel == 0,
            "modifier",
        )?;
        let [x, y] = v.src.as_slice() else {
            return Err("arity");
        };
        let a = self.operand(inst, *x)?;
        let b = self.operand(inst, *y)?;
        let result = match inst.name() {
            "v_add_nc_u32" => self.emit("OpIAdd", &a, &b),
            "v_sub_nc_u32" => self.emit("OpISub", &a, &b),
            "v_subrev_nc_u32" => self.emit("OpISub", &b, &a),
            "v_xor_b32" => self.emit("OpBitwiseXor", &a, &b),
            "v_or_b32" => self.emit("OpBitwiseOr", &a, &b),
            "v_and_b32" => self.emit("OpBitwiseAnd", &a, &b),
            "v_mul_u32_u24" => {
                let mask = self.constant(0xffffff);
                let lo = self.emit("OpBitwiseAnd", &a, &mask);
                let hi = self.emit("OpBitwiseAnd", &b, &mask);
                self.emit("OpIMul", &lo, &hi)
            }
            "v_lshlrev_b32" | "v_lshrrev_b32" => {
                // SPIR-V shifts outside the bit width would be undefined.
                let mask = self.constant(31);
                let count = self.emit("OpBitwiseAnd", &a, &mask);
                let op = if inst.name() == "v_lshlrev_b32" {
                    "OpShiftLeftLogical"
                } else {
                    "OpShiftRightLogical"
                };
                self.emit(op, &b, &count)
            }
            _ => return Err("not lowered"),
        };
        self.ids.insert(
            inst.write(Reg::V(dst)).ok_or("missing SSA destination")?,
            result,
        );
        Ok(())
    }
}

fn lower(bytes: &[u8], wave: u32) -> Check<String> {
    let p = program(bytes, wave)?;
    let decoded = shape(&p)?;
    let ir = ir::build(&p.code, p.wave64, p.vgprs).map_err(|_| "IR")?;
    let [block] = ir.blocks.as_slice() else {
        return Err("block count");
    };
    require(
        block.phis.is_empty()
            && block.preds.is_empty()
            && block.exit == Exit::End
            && block
                .insts
                .iter()
                .map(|i| &i.machine)
                .eq(decoded.iter().filter(|i| i.name() != Some("s_waitcnt"))),
        "unexpected IR rewrite",
    )?;
    let ins = &block.insts;
    let store = ins.len() - 2;
    let tracked = resource::track(&ir, &p.layout, p.stage, None).map_err(|_| "resource tracing")?;
    let address = |offset| Address {
        param: 0,
        offset,
        dynamic: None,
    };
    let descriptor = |site, load| Descriptor {
        site: (0, site),
        role: Role::Resource,
        source: Source::Loaded {
            load: (0, load),
            first: 0,
        },
    };
    require(
        tracked.scalar == [((0, 2), address(0)), ((0, 3), address(32))]
            && tracked.descriptors == [descriptor(5, 2), descriptor(store, 3)],
        "descriptor provenance",
    )?;
    for site in [5, store] {
        require(
            ins[site].read(Reg::V(1)) == ins[4].write(Reg::V(1))
                && ins[site].read(Reg::S(2)) == ins[0].write(Reg::S(2)),
            "unsafe address",
        )?;
    }
    // The accepted address is ((group.x << 8) + (local.x << 2)) / 4.
    // One-dimensional, complete groups of 64 imply exactly GlobalInvocationId.x.
    let mut out = Lower::default();
    out.ids
        .insert(ins[4].read(Reg::V(0)).ok_or("lane ID")?, "%lane".into());
    out.ids.insert(
        ins[5].write(Reg::V(2)).ok_or("loaded dword")?,
        "%data".into(),
    );
    for inst in &ins[6..store] {
        out.alu(inst)?;
    }
    let Fields::Buffer {
        data: Some(operand),
        ..
    } = ins[store].fields
    else {
        return Err("store");
    };
    let result = out.operand(&ins[store], operand)?;
    let mut constants = String::new();
    out.constants.insert(0);
    for c in out.constants {
        writeln!(constants, "%c{c} = OpConstant %uint {c}").unwrap();
    }
    Ok(include_str!("kernel.spvasm")
        .replace("@CONSTANTS@", &constants)
        .replace("@BODY@", &out.code)
        .replace("@RESULT@", &result))
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    let bytes = std::fs::read(&args[1]).unwrap();
    if args[2] == "--dxil-only" {
        let host = jaxe_shader::emit::translate(&bytes).expect("Jaxe host control");
        std::fs::write(&args[3], host.dxil).unwrap();
        return;
    }
    match lower(&bytes, args[2].parse().unwrap()) {
        Ok(text) => {
            // Optional independent host translator control. No DXIL enters the SPIR-V path.
            if let Some(output) = args.get(3) {
                let host = jaxe_shader::emit::translate(&bytes).expect("Jaxe host control");
                assert_eq!(host.stage, HwStage::Cs);
                std::fs::write(output, host.dxil).unwrap();
            }
            print!("{text}");
        }
        Err(why) => {
            eprintln!("declined: {why}");
            std::process::exit(3);
        }
    }
}
