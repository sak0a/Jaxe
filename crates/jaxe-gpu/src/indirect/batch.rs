//! One indirect execution for the parts of a single dispatch. Never group
//! independent commands or infer their dimensions from CPU-visible data.

use super::*;
use std::sync::{Mutex, OnceLock};
use windows::core::Interface;

const STRIDE: u32 = 16;

fn enabled() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| std::env::var("JAXE_INDIRECT_SPLIT_BATCH").as_deref() == Ok("1"))
}

pub(crate) struct Batch {
    pub(crate) buffer: ID3D12Resource,
    pub(crate) at: u64,
    pub(crate) signature: &'static ID3D12CommandSignature,
}

// Called only for an uncounted, single-record dispatch already chosen for
// splitting by group_base and bounded. Restrict the experiment to the known
// OVER set (always SPLIT parts), not resolution-dependent filters or unknowns.
pub(crate) fn prepare(
    list: &HostList,
    src: (&ID3D12Resource, u64),
    pipeline: &crate::pipeline::host::HostPipeline,
    stride: u32,
    base: (u32, u32),
) -> Option<Batch> {
    // Signature creation alone cannot prove root updates are executable
    // on a translation layer without device-generated commands.
    if !enabled() || stride != 12 || crate::host::on_wine() {
        return None;
    }
    let stage = pipeline.stages.first()?;
    let (param, words) = stage.user_data?;
    if base.0 != param || base.1 >= words || !OVER.contains(&stage.shader.hash.as_str()) {
        return None;
    }
    let spec = (2, 12, 1);
    validate_layout(spec, src.1, None)?;
    #[cfg(feature = "diagnostics")]
    ELIGIBLE.fetch_add(1, std::sync::atomic::Ordering::Relaxed);

    // Keep the existing clamp as the fallback, including compilation failure.
    static SHADER: OnceLock<Option<Clamp>> = OnceLock::new();
    let shader = SHADER
        .get_or_init(|| {
            make_from(
                &host()?.device,
                &format!("#define SPLIT_BATCH_LAYOUT 1\n{SOURCE}"),
            )
            .map_err(|e| tracing::warn!(%e, "split batch clamp unavailable"))
            .ok()
        })
        .as_ref()?;
    let signature = signature(&pipeline.root, base)?;
    let budget = list.budget()?;
    let (buffer, at) = list.indirect_slot(u64::from(SPLIT) * u64::from(STRIDE))?;
    // False means no clamp work was recorded. No retry after charging the
    // budget or changing the host's root signature.
    clamp_into_at(
        list,
        shader,
        (&buffer, at),
        budget,
        src,
        None,
        spec,
        IN_PARTS,
    )
    .then_some(Batch {
        buffer,
        at,
        signature,
    })
}

// Keep the exact root alive with its signature, including across title
// pipeline release. Cap process-lifetime entries (also used by passes) and
// cache refusals so an unsupported device doesn't retry every dispatch.
type Entry = (
    ID3D12RootSignature,
    (u32, u32),
    Option<&'static ID3D12CommandSignature>,
);

fn signature(
    root: &ID3D12RootSignature,
    base: (u32, u32),
) -> Option<&'static ID3D12CommandSignature> {
    static MADE: Mutex<Vec<Entry>> = Mutex::new(Vec::new());
    let mut made = MADE.lock().unwrap_or_else(|e| e.into_inner());
    // Comparing COM wrappers queries IUnknown on every miss. The held
    // reference prevents address reuse for this more restrictive lookup.
    if let Some((_, _, existing)) = made
        .iter()
        .find(|(r, b, _)| r.as_raw() == root.as_raw() && *b == base)
    {
        return *existing;
    }
    if made.len() >= 64 {
        return None;
    }
    let created = create(&host()?.device, root, base).map(|s| {
        let s: &'static ID3D12CommandSignature = Box::leak(Box::new(s));
        #[cfg(feature = "diagnostics")]
        crate::passes::signature(s, D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH.0 as u32);
        s
    });
    made.push((root.clone(), base, created));
    created
}

fn create(
    device: &ID3D12Device,
    root: &ID3D12RootSignature,
    (param, word): (u32, u32),
) -> Option<ID3D12CommandSignature> {
    let args = [
        D3D12_INDIRECT_ARGUMENT_DESC {
            Type: D3D12_INDIRECT_ARGUMENT_TYPE_CONSTANT,
            Anonymous: D3D12_INDIRECT_ARGUMENT_DESC_0 {
                Constant: D3D12_INDIRECT_ARGUMENT_DESC_0_1 {
                    RootParameterIndex: param,
                    DestOffsetIn32BitValues: word,
                    Num32BitValuesToSet: 1,
                },
            },
        },
        D3D12_INDIRECT_ARGUMENT_DESC {
            Type: D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH,
            ..Default::default()
        },
    ];
    let desc = D3D12_COMMAND_SIGNATURE_DESC {
        ByteStride: STRIDE,
        NumArgumentDescs: args.len() as u32,
        pArgumentDescs: args.as_ptr(),
        NodeMask: 0,
    };
    let mut signature = None;
    // SAFETY: args lives through creation. This exact root declares the
    // user-data constants and prepare checked the target dword.
    unsafe { device.CreateCommandSignature(&desc, root, &mut signature) }
        .map_err(|e| tracing::warn!(%e, param, word, "split batch signature refused"))
        .ok()?;
    signature
}

#[cfg(feature = "diagnostics")]
static ELIGIBLE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
#[cfg(feature = "diagnostics")]
pub(crate) static RECORDED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

#[cfg(feature = "diagnostics")]
pub(crate) fn report(frames: f64) {
    use std::sync::atomic::Ordering::Relaxed;
    if enabled() {
        let eligible = ELIGIBLE.swap(0, Relaxed);
        let recorded = RECORDED.swap(0, Relaxed);
        tracing::debug!(frames, eligible, recorded, "indirect split batch window");
    }
}

#[cfg(test)]
mod native;
