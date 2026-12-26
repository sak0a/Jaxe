//! Native D3D12 check of the packed clamp and a root-bearing dispatch signature.
use super::*;
use crate::host::transition;
use windows::Win32::Foundation::HANDLE;
use windows::Win32::Graphics::{Direct3D::D3D_FEATURE_LEVEL_12_0, Dxgi::Common::DXGI_SAMPLE_DESC};

// make_from supplies b0 (six words), t0..t1 and u0..u1. Only b0[1] is
// indirect. Use atomics so a duplicated or misbased part cannot pass by
// overwriting another part's identical answer. Bound even a corrupt base.
const CONSUMER: &str = r#"
cbuffer Params : register(b0) {
    uint leftTag, firstGroup, rightTag, phase, tag4, tag5;
};
RWStructuredBuffer<uint> hits : register(u0);
[numthreads(1, 1, 1)]
void main(uint3 group : SV_GroupID) {
    uint slot = 115202u;
    if (leftTag == 101u && rightTag == 303u && tag4 == 505u && tag5 == 606u
        && group.y == 0u && group.z == 0u) {
        if (phase == 0u && firstGroup < 115200u && group.x < 115200u - firstGroup) {
            slot = firstGroup + group.x;
        } else if ((phase == 1u || phase == 2u) && firstGroup == 0u && group.x == 0u) {
            slot = 115200u + phase - 1u;
        }
    }
    uint previous;
    InterlockedAdd(hits[slot], 1u, previous);
}
"#;

const GROUPS: usize = 115_200;
const HIT_BYTES: u64 = 4 * (GROUPS as u64 + 3);
const BUDGET_BYTES: u64 = 256;
const START: u64 = 16;
const PACKET_BYTES: u64 = 160; // 16-byte canaries around eight 16-byte commands
const TOTAL: u64 = HIT_BYTES + BUDGET_BYTES + PACKET_BYTES;

fn buffer(
    device: &ID3D12Device,
    heap: D3D12_HEAP_TYPE,
    bytes: u64,
    state: D3D12_RESOURCE_STATES,
) -> ID3D12Resource {
    let props = D3D12_HEAP_PROPERTIES {
        Type: heap,
        CreationNodeMask: 1,
        VisibleNodeMask: 1,
        ..Default::default()
    };
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
        Width: bytes,
        Height: 1,
        DepthOrArraySize: 1,
        MipLevels: 1,
        SampleDesc: DXGI_SAMPLE_DESC {
            Count: 1,
            Quality: 0,
        },
        Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
        Flags: if heap == D3D12_HEAP_TYPE_DEFAULT {
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS
        } else {
            D3D12_RESOURCE_FLAG_NONE
        },
        ..Default::default()
    };
    let mut resource = None;
    // SAFETY: live descriptors and an output slot of the requested type.
    unsafe {
        device.CreateCommittedResource(
            &props,
            D3D12_HEAP_FLAG_NONE,
            &desc,
            state,
            None,
            &mut resource,
        )
    }
    .expect("create test buffer");
    resource.expect("test resource")
}

fn check_packet(packet: &[u32], groups: u32) {
    assert_eq!(&packet[..4], &[0xa5a5a5a5; 4]);
    assert_eq!(&packet[36..], &[0xa5a5a5a5; 4]);
    for (part, record) in packet[4..36].chunks_exact(4).enumerate() {
        let base = part as u32 * PART;
        assert_eq!(record, &[base, groups.saturating_sub(base).min(PART), 1, 1]);
    }
}

#[test]
#[ignore = "requires a native D3D12 device and D3DCompile cs_5_1"]
fn packed_dispatch_covers_each_group_once_and_preserves_constants() {
    assert!(!crate::host::on_wine(), "native D3D12 only");
    assert_eq!((SPLIT, STRIDE, PART), (8, 16, 65_535));
    let mut device: Option<ID3D12Device> = None;
    // SAFETY: default adapter and a local output slot.
    unsafe { D3D12CreateDevice(None, D3D_FEATURE_LEVEL_12_0, &mut device) }.unwrap();
    let device = device.unwrap();
    let clamp = make_from(&device, &format!("#define SPLIT_BATCH_LAYOUT 1\n{SOURCE}")).unwrap();
    let consumer = make_from(&device, CONSUMER).unwrap();
    let signature = create(&device, &consumer.root, (0, 1)).expect("constant + dispatch");
    let copy_in = D3D12_RESOURCE_STATE_COPY_DEST;
    let copy_out = D3D12_RESOURCE_STATE_COPY_SOURCE;
    let uav = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    let indirect = D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;

    for groups in [GROUPS as u32, 0] {
        let upload = buffer(
            &device,
            D3D12_HEAP_TYPE_UPLOAD,
            TOTAL + 32,
            D3D12_RESOURCE_STATE_GENERIC_READ,
        );
        let readback = buffer(&device, D3D12_HEAP_TYPE_READBACK, TOTAL, copy_in);
        let local = |bytes| buffer(&device, D3D12_HEAP_TYPE_DEFAULT, bytes, copy_in);
        let hits = local(HIT_BYTES);
        let budget = local(BUDGET_BYTES);
        let packet = local(PACKET_BYTES);

        // SAFETY: upload holds eight header words and TOTAL initialization
        // bytes. All command objects and buffers live through the fence.
        let result = unsafe {
            let mut ptr = std::ptr::null_mut();
            let empty = D3D12_RANGE::default();
            upload.Map(0, Some(&empty), Some(&mut ptr)).unwrap();
            let words = ptr.cast::<u32>();
            std::ptr::write_bytes(words, 0, 8 + (TOTAL / 4) as usize);
            std::ptr::copy_nonoverlapping([groups, 1, 1].as_ptr(), words.add(5), 3);
            // Leave all command slots empty. Only poison the canaries.
            std::ptr::write_bytes(words.add(8), 0xa5, 4);
            std::ptr::write_bytes(words.add(8 + 36), 0xa5, 4);
            upload.Unmap(0, None);

            let queue: ID3D12CommandQueue = device
                .CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
                    Type: D3D12_COMMAND_LIST_TYPE_DIRECT,
                    ..Default::default()
                })
                .unwrap();
            let alloc: ID3D12CommandAllocator = device
                .CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT)
                .unwrap();
            let list: ID3D12GraphicsCommandList = device
                .CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &alloc, None)
                .unwrap();
            let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
            list.CopyBufferRegion(&packet, 0, &upload, 32, PACKET_BYTES);
            list.CopyBufferRegion(&budget, 0, &upload, 32 + PACKET_BYTES, BUDGET_BYTES);
            list.CopyBufferRegion(
                &hits,
                0,
                &upload,
                32 + PACKET_BYTES + BUDGET_BYTES,
                HIT_BYTES,
            );
            list.ResourceBarrier(&[
                transition(&packet, copy_in, uav),
                transition(&budget, copy_in, uav),
                transition(&hits, copy_in, uav),
            ]);
            assert!(record_clamp_at(
                &clamp,
                &list,
                (&packet, START),
                budget.GetGPUVirtualAddress(),
                (&upload, 20),
                None,
                (2, 12, 1),
                IN_PARTS,
            ));
            // Test-only preflight. Never execute commands with unverified
            // dimensions if a layout or clamp regression has occurred.
            let common = D3D12_RESOURCE_STATE_COMMON;
            list.ResourceBarrier(&[transition(&packet, uav, copy_out)]);
            list.CopyBufferRegion(&readback, 0, &packet, 0, PACKET_BYTES);
            list.ResourceBarrier(&[
                transition(&packet, copy_out, common),
                transition(&budget, uav, common),
                transition(&hits, uav, common),
            ]);
            let submit = |value: u64| {
                list.Close().unwrap();
                crate::paging::execute(&queue, &[Some(list.cast().unwrap())]);
                queue.Signal(&fence, value).unwrap();
                // A null event makes SetEventOnCompletion wait synchronously.
                fence
                    .SetEventOnCompletion(value, HANDLE::default())
                    .unwrap();
                device.GetDeviceRemovedReason().unwrap();
                assert_eq!(fence.GetCompletedValue(), value);
            };
            submit(1);
            let mut mapped = std::ptr::null_mut();
            let range = D3D12_RANGE {
                Begin: 0,
                End: PACKET_BYTES as usize,
            };
            readback.Map(0, Some(&range), Some(&mut mapped)).unwrap();
            let checked =
                std::slice::from_raw_parts(mapped.cast::<u32>(), (PACKET_BYTES / 4) as usize)
                    .to_vec();
            readback.Unmap(0, Some(&empty));
            check_packet(&checked, groups);
            alloc.Reset().unwrap();
            list.Reset(&alloc, None).unwrap();
            list.ResourceBarrier(&[
                transition(&packet, common, indirect),
                transition(&budget, common, uav),
                transition(&hits, common, uav),
            ]);
            list.SetComputeRootSignature(&consumer.root);
            list.SetPipelineState(&consumer.pso);
            let constants = [101u32, u32::MAX, 303, 0, 505, 606];
            list.SetComputeRoot32BitConstants(0, 6, constants.as_ptr().cast(), 0);
            list.SetComputeRootShaderResourceView(1, upload.GetGPUVirtualAddress());
            list.SetComputeRootShaderResourceView(2, upload.GetGPUVirtualAddress());
            list.SetComputeRootUnorderedAccessView(3, hits.GetGPUVirtualAddress());
            list.SetComputeRootUnorderedAccessView(4, budget.GetGPUVirtualAddress());
            list.ExecuteIndirect(&signature, SPLIT, &packet, START, None, 0);

            // Check D3D12's implicit zero, then the engine's explicit reset.
            // Leave all other constants and descriptors bound across both.
            for phase in [1, 2] {
                list.ResourceBarrier(&[D3D12_RESOURCE_BARRIER {
                    Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
                    ..Default::default()
                }]);
                if phase == 2 {
                    // Poison again so a missing explicit reset is observable.
                    list.SetComputeRoot32BitConstant(0, u32::MAX, 1);
                    list.SetComputeRoot32BitConstant(0, 0, 1);
                }
                list.SetComputeRoot32BitConstant(0, phase, 3);
                list.Dispatch(1, 1, 1);
            }
            list.ResourceBarrier(&[
                transition(&packet, indirect, copy_out),
                transition(&budget, uav, copy_out),
                transition(&hits, uav, copy_out),
            ]);
            list.CopyBufferRegion(&readback, 0, &packet, 0, PACKET_BYTES);
            list.CopyBufferRegion(&readback, PACKET_BYTES, &budget, 0, BUDGET_BYTES);
            list.CopyBufferRegion(&readback, PACKET_BYTES + BUDGET_BYTES, &hits, 0, HIT_BYTES);
            submit(2);
            let mut mapped = std::ptr::null_mut();
            readback.Map(0, None, Some(&mut mapped)).unwrap();
            let result =
                std::slice::from_raw_parts(mapped.cast::<u32>(), (TOTAL / 4) as usize).to_vec();
            readback.Unmap(0, Some(&empty));
            result
        };

        let (packet, rest) = result.split_at((PACKET_BYTES / 4) as usize);
        let (budget, hits) = rest.split_at((BUDGET_BYTES / 4) as usize);
        check_packet(packet, groups);
        assert_eq!(budget[0], groups * 64);
        assert_eq!((budget[5], budget[6]), (0, 1));
        assert_eq!(
            &hits[GROUPS..],
            &[1, 1, 0],
            "reset probes and invalid accesses"
        );
        for (i, &n) in hits[..GROUPS].iter().enumerate() {
            assert_eq!(
                n,
                u32::from(i < groups as usize),
                "{groups} groups, index {i}"
            );
        }
    }
}
