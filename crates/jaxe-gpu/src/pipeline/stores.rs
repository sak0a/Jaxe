//! Writes that can reach the host copy of title memory or a texture.
use jaxe_shader::NativeProgram;
use jaxe_shader::gfx10::{Encoding, decode};

#[derive(Default)]
pub(super) struct Stores {
    pub buffers: bool,
    pub by_address: bool,
    pub images: bool,
}

const ALL: Stores = Stores {
    buffers: true,
    by_address: true,
    images: true,
};

/// Classify all three kinds of writes from one control-flow decode per
/// program, including on translation cache hits. Unrecognised opcodes retain
/// the conservative fallback for their encoding. A decode error covers all.
pub(super) fn classify(programs: &[NativeProgram]) -> Stores {
    if programs.is_empty() {
        return ALL;
    }
    let writes = |name: &str| name.contains("store") || name.contains("atomic");
    let mut stores = Stores::default();
    for program in programs {
        let Ok(code) = decode(&program.code) else {
            return ALL;
        };
        for i in &code {
            match i.encoding {
                Encoding::Mimg => stores.images |= i.name().is_none_or(writes),
                Encoding::Mubuf
                | Encoding::Mtbuf
                | Encoding::Smem
                | Encoding::Flat
                | Encoding::Global => {
                    // Scratch is private. Typed and untyped buffer views
                    // write buffers but never through raw title addresses.
                    if i.name().is_none_or(|n| writes(n) && !n.contains("scratch")) {
                        stores.buffers = true;
                        stores.by_address |= matches!(
                            i.encoding,
                            Encoding::Smem | Encoding::Flat | Encoding::Global
                        );
                    }
                }
                Encoding::Sop1
                    if i.name()
                        .is_none_or(|n| matches!(n, "s_setpc_b64" | "s_swappc_b64")) =>
                {
                    stores.buffers = true;
                    stores.by_address = true;
                }
                _ => continue,
            }
            if stores.by_address && stores.images {
                return ALL;
            }
        }
    }
    stores
}

#[cfg(test)]
mod tests {
    use super::*;
    use jaxe_shader::HwStage;

    const END: u32 = 0xbf81_0000; // s_endpgm
    const BUFFER: u32 = 0xe070_0000; // buffer_store_dword
    const IMAGE: u32 = 0xf020_0000; // image_store
    const GLOBAL: u32 = 0xdc70_8000; // global_store_dword

    fn flags(programs: &[&[u32]]) -> [bool; 3] {
        let programs: Vec<_> = programs
            .iter()
            .map(|words| NativeProgram {
                stage: HwStage::Cs,
                wave64: false,
                vgprs: 32,
                layout: vec![],
                used: vec![],
                io: Default::default(),
                code: words.iter().flat_map(|w| w.to_le_bytes()).collect(),
            })
            .collect();
        let stores = classify(&programs);
        [stores.buffers, stores.by_address, stores.images]
    }

    #[test]
    fn distinguishes_view_address_and_texture_writes_across_programs() {
        let view = [true, false, false];
        let address = [true, true, false];
        let image = [false, false, true];
        assert_eq!(flags(&[&[BUFFER, 0, END]]), view);
        assert_eq!(flags(&[&[0xe804_0000, 0, END]]), view); // typed store
        assert_eq!(flags(&[&[0xe0c8_0000, 0, END]]), view); // buffer_atomic_add
        assert_eq!(flags(&[&[0xf440_0000, 0, END]]), address); // s_store_dword
        assert_eq!(flags(&[&[0xdc70_0000, 0, END]]), address); // flat store
        assert_eq!(flags(&[&[GLOBAL, 0, END]]), address);
        assert_eq!(flags(&[&[IMAGE, 0, END]]), image);
        assert_eq!(flags(&[&[0xf044_0000, 0, END]]), image); // image_atomic_add
        assert_eq!(flags(&[&[BUFFER, 0, IMAGE, 0, END]]), [true, false, true]);
        assert_eq!(flags(&[&[IMAGE, 0, END], &[GLOBAL, 0, END]]), [true; 3]);
    }

    #[test]
    fn ignores_scratch_reads_and_unreachable_stores() {
        let reads = [0xe030_0000, 0, 0xf000_0000, 0, END];
        let scratch = [0xf454_0000, 0, 0xdc70_4000, 0, END];
        assert_eq!(flags(&[&reads, &scratch]), [false; 3]);
        assert_eq!(flags(&[&[END, GLOBAL, 0, IMAGE, 0]]), [false; 3]);
        // s_cbranch_scc1 reaches an image store beyond the first end.
        assert_eq!(
            flags(&[&[0xbf85_0001, END, IMAGE, 0, END]]),
            [false, false, true]
        );
    }

    #[test]
    fn preserves_conservative_fallbacks_for_unknown_code() {
        assert_eq!(flags(&[]), [true; 3]);
        assert_eq!(flags(&[&[END], &[BUFFER]]), [true; 3]); // truncated
        assert_eq!(flags(&[&[0xe040_0000, 0, END]]), [true, false, false]); // unknown MUBUF
        assert_eq!(flags(&[&[0xf018_0000, 0, END]]), [false, false, true]); // unknown MIMG
        for jump in [0xbe80_2000, 0xbe80_2100, 0xbe80_0000] {
            // s_setpc_b64, s_swappc_b64 and unknown SOP1
            assert_eq!(flags(&[&[jump, END]]), [true, true, false]);
        }
    }
}
