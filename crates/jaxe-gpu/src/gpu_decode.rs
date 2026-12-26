//! GPU reconstruction of large BC1 BCPack streams after CPU entropy decoding.
//! Use an independent compute queue. Workers never queue behind another decode.
use crate::{host, hostmem::Pool, rt};
use std::sync::{OnceLock, Mutex, atomic::Ordering};
use windows::Win32::Graphics::Direct3D12::*;
use windows::core::Interface;

mod compact;

const SHADER: &str = r#"
cbuffer Shape : register(b0) { uint count; };
ByteAddressBuffer src : register(t0);
RWByteAddressBuffer dst : register(u0);
#ifndef COMPACT
uint rgb565(uint3 v){return ((v.x & 31)<<11) | ((v.y & 63)<<5) | (v.z & 31);}
uint3 unpack3(uint x){return uint3(x,x>>8,x>>16)&255;}
#endif
[numthreads(64,1,1)]
void main(uint3 id:SV_DispatchThreadID) {
    if(id.x>=count) return;
    uint i=id.x+256;
#ifdef COMPACT
    uint pair=0;
#else
    uint3 a=0,b=0;
#endif
    [loop] for(uint j=0;j<64;j++){
#ifdef COMPACT
        uint2 v=src.Load2(i*12);
        // The six high bits are at 4,10,15 and the same offsets plus 16.
        // Exclude them from the add so no carry can escape a field, then
        // XOR them back with each field's own carry, modulo its width.
        const uint H=0x84108410u;
        pair=((pair&~H)+(v.x&~H))^((pair^v.x)&H);
        uint d=v.y&255;
#else
        uint4 v=src.Load4(i*16);
        a+=unpack3(v.x);
        b+=unpack3(v.y);
        uint d=v.w&255;
#endif
        if(!d) break;
        i-=d;
    }
    i=id.x+256;
    uint ix=0;
    [loop] for(uint k=0;k<64;k++){
#ifdef COMPACT
        uint2 v=src.Load2(i*12+4).yx;
#else
        uint2 v=src.Load2(i*16+8);
#endif
        ix=((ix&0x55555555u)+(v.x&0x55555555u))^((ix^v.x)&0xaaaaaaaau);
        uint d=v.y>>8;
        if(!d) break;
        i-=d;
    }
    uint code=((ix>>1)&0x55555555u)|((ix^(ix<<1))&0xaaaaaaaau);
#ifndef COMPACT
    uint pair=rgb565(a)|(rgb565(b)<<16);
#endif
    dst.Store2(id.x*8,uint2(pair,code));
}
"#;

const MAX: usize = 262144;

struct Engine {
    pass: rt::Pass,
    compact: bool,
    queue: ID3D12CommandQueue,
    allocator: ID3D12CommandAllocator,
    list: ID3D12GraphicsCommandList,
    fence: ID3D12Fence,
    source: ID3D12Resource,
    target: ID3D12Resource,
    result: ID3D12Resource,
    serial: u64,
    disabled: bool,
}

impl Engine {
    fn new(h: &host::Host, compact: bool) -> Option<Self> {
        let device = &h.device;
        // The layout belongs to the engine, just like its shader and source.
        let variant;
        let (shader, stride) = if compact {
            variant = format!("#define COMPACT 1\n{SHADER}");
            (variant.as_str(), size_of::<compact::Row>())
        } else {
            (SHADER, size_of::<[u32; 4]>())
        };
        let pass = rt::pass(device, "BC1 unpack", shader, &rt::DECODE_ROOT)?;
        let (source, _) = h.upload_buffer(Pool::Upload, ((MAX + 256) * stride) as u64)?;
        let result = h.read_back_buffer(Pool::ReadBack, (MAX * 8) as u64)?;
        let target = h.uav_buffer(Pool::Copies, (MAX * 8) as u64)?;
        let kind = D3D12_COMMAND_LIST_TYPE_COMPUTE;
        // SAFETY: private allocator, buffers and queue on the same device.
        unsafe {
            source.Unmap(0, None);
            let queue = device
                .CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
                    Type: kind,
                    ..Default::default()
                })
                .ok()?;
            let allocator = device.CreateCommandAllocator(kind).ok()?;
            let list: ID3D12GraphicsCommandList =
                device.CreateCommandList(0, kind, &allocator, None).ok()?;
            list.Close().ok()?;
            let fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).ok()?;
            if compact {
                tracing::info!(stride, "GPU BC1 compact upload engine initialized");
            }
            Some(Self {
                pass,
                compact,
                queue,
                allocator,
                list,
                fence,
                source,
                target,
                result,
                serial: 0,
                disabled: false,
            })
        }
    }

    fn execute(&mut self, records: &[[u32; 4]], out: &mut [u8]) -> Option<()> {
        use windows::Win32::{
            Foundation::{CloseHandle, WAIT_OBJECT_0},
            System::Threading::{CreateEventW, WaitForSingleObject},
        };
        let n = records.len().checked_sub(256)?;
        if self.disabled || n == 0 || n > MAX || out.len() != n * 8 {
            return None;
        }
        // Any failure poisons the lane. In particular never recycle in-flight
        // memory after a timeout. The process-wide owner retains all resources.
        self.disabled = true;
        self.serial += 1;
        let list = &self.list;
        // SAFETY: bc1_residuals validated all back references and chain lengths.
        // The previous fence completed, and no other caller holds this engine.
        unsafe {
            self.allocator.Reset().ok()?;
            list.Reset(&self.allocator, &self.pass.pso).ok()?;
            let mut mapped = std::ptr::null_mut();
            self.source
                .Map(0, Some(&D3D12_RANGE::default()), Some(&mut mapped))
                .ok()?;
            if self.compact {
                // The mapped upload buffer is aligned for u32. It holds
                // MAX + 256 rows, and this dispatch exclusively owns it.
                let dst = std::slice::from_raw_parts_mut(mapped.cast(), records.len());
                compact::write(dst, records);
            } else {
                std::ptr::copy_nonoverlapping(records.as_ptr(), mapped.cast(), records.len());
            }
            self.source.Unmap(0, None);
            list.SetComputeRootSignature(&self.pass.root);
            list.SetComputeRoot32BitConstant(0, n as u32, 0);
            list.SetComputeRootShaderResourceView(1, self.source.GetGPUVirtualAddress());
            list.SetComputeRootUnorderedAccessView(2, self.target.GetGPUVirtualAddress());
            list.Dispatch(n.div_ceil(64) as u32, 1, 1);
            list.ResourceBarrier(&[host::transition(
                &self.target,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.CopyBufferRegion(&self.result, 0, &self.target, 0, out.len() as u64);
            list.Close().ok()?;
            crate::paging::execute(&self.queue, &[Some(list.cast().ok()?)]);
            self.queue.Signal(&self.fence, self.serial).ok()?;
            let event = CreateEventW(None, false, false, None).ok()?;
            if self.fence.SetEventOnCompletion(self.serial, event).is_err() {
                let _ = CloseHandle(event);
                return None;
            }
            // On timeout retain the outstanding handle with the poisoned
            // process-wide engine. The GPU can still signal it.
            if WaitForSingleObject(event, 250) != WAIT_OBJECT_0 {
                return None;
            }
            let _ = CloseHandle(event);
            if self.fence.GetCompletedValue() != self.serial {
                return None;
            }
            self.result
                .Map(
                    0,
                    Some(&D3D12_RANGE {
                        Begin: 0,
                        End: out.len(),
                    }),
                    Some(&mut mapped),
                )
                .ok()?;
            std::ptr::copy_nonoverlapping(mapped.cast(), out.as_mut_ptr(), out.len());
            self.result.Unmap(0, Some(&D3D12_RANGE::default()));
        }
        self.disabled = false;
        Some(())
    }
}

pub fn bc1(source: &[u8], out: &mut [u8], tables: &jaxe_formats::bcpack::Tables) -> bool {
    static ENGINE: OnceLock<Option<Mutex<Engine>>> = OnceLock::new();
    if !(256 * 1024..=MAX * 8).contains(&out.len()) || !out.len().is_multiple_of(8) {
        crate::work::BC1_SIZE.fetch_add(1, Ordering::Relaxed);
        return false;
    }
    if !jaxe_core::config::frame_feature("JAXE_GPU_BCPACK")
        || std::env::var("JAXE_BCPACK_SCALAR").as_deref() == Ok("1")
    {
        crate::work::BC1_OFF.fetch_add(1, Ordering::Relaxed);
        return false;
    }
    let Some(engine) = ENGINE.get_or_init(|| {
        let compact = std::env::var("JAXE_GPU_BC1_COMPACT").as_deref() == Ok("1");
        Engine::new(host::host()?, compact).map(Mutex::new)
    }) else {
        crate::work::BC1_DEVICE.fetch_add(1, Ordering::Relaxed);
        return false;
    };
    let Ok(mut e) = engine.try_lock() else {
        crate::work::BC1_BUSY.fetch_add(1, Ordering::Relaxed);
        return false;
    };
    if e.disabled {
        crate::work::BC1_DEVICE.fetch_add(1, Ordering::Relaxed);
        return false;
    }
    use jaxe_formats::bcpack::{bc1_gpu_records, Bc1Fallback};
    let (input, checkpoints) = match bc1_gpu_records(source, out.len() / 8, tables, true) {
        Ok(records) => records,
        Err(Bc1Fallback::Invalid) => {
            crate::work::BC1_INPUT.fetch_add(1, Ordering::Relaxed);
            return false;
        }
        Err(Bc1Fallback::LongChain) => {
            crate::work::BC1_DEPTH.fetch_add(1, Ordering::Relaxed);
            return false;
        }
    };
    if e.execute(&input, out).is_none() {
        crate::work::BC1_ERROR.fetch_add(1, Ordering::Relaxed);
        tracing::warn!("GPU texture decode failed, returning to CPU");
        return false;
    }
    crate::work::BC1_CHECKPOINTS.fetch_add(checkpoints as u64, Ordering::Relaxed);
    crate::work::GPU_DECODE.fetch_add(out.len() as u64, Ordering::Relaxed);
    true
}

#[test]
#[ignore = "uses the D3D12 adapter"]
fn compute_reconstructs_bc1_history_and_tail() {
    for compact in [false, true] {
        check_bc1_history_and_tail(compact);
    }
}

#[cfg(test)]
fn check_bc1_history_and_tail(compact: bool) {
    let mut e = Engine::new(host::host().unwrap(), compact).unwrap();
    let mut input = vec![[0u32; 4]; 256 + 65];
    input[255] = [31, 63 << 8, 0x55555555, 0];
    input[256] = [0, 0, 0, 0x101];
    input[257] = [1, 1 << 8, 0x55555555, 0x101];
    input[320] = [0x1f0000, 31, 0, 0];
    let mut out = [0u8; 65 * 8];
    for _ in 0..2 {
        e.execute(&input, &mut out).unwrap();
        assert_eq!(&out[..8], &[0, 248, 224, 7, 170, 170, 170, 170]);
        assert_eq!(&out[8..16], &[0, 0, 0, 0, 255, 255, 255, 255]);
        assert_eq!(&out[512..], &[31, 0, 0, 248, 0, 0, 0, 0]);
    }

    // Drive every channel through wraparound with independent index links.
    // The last output uses 63 color edges plus the leaf.
    input[256] = [0; 4];
    for (i, row) in input[257..].iter_mut().enumerate() {
        *row = [0xffffff, 0x010101, 0, u32::from(i != 0)];
    }
    e.execute(&input, &mut out).unwrap();
    let rgb = |x: u16| ((x & 31) << 11) | ((x & 63) << 5) | (x & 31);
    for (i, bytes) in out.chunks_exact(8).enumerate() {
        let n = i as u16;
        assert_eq!(&bytes[..2], &rgb(64 - n).to_le_bytes());
        assert_eq!(&bytes[2..4], &rgb(n).to_le_bytes());
        assert_eq!(&bytes[4..], &[0; 4]);
    }
}
