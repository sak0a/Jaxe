// One group per certified immutable run. Keep the 5 D3D12/Vulkan dwords
// (including signed BaseVertexLocation bits) separate from the ID stream.
StructuredBuffer<uint> stream : register(t0); // N, D, live epoch, byte stride, IDs
StructuredBuffer<uint> table : register(t1); // epoch, D, immutable tuples
RWStructuredBuffer<uint> args : register(u0); // canary, count, canaries, records, canary
groupshared uint prefix[64];

[numthreads(64, 1, 1)]
void main(uint lane : SV_GroupIndex) {
    uint n = stream[0], d = stream[1];
    bool good = n <= 64 && d <= 64 && stream[2] == table[0] &&
                d == table[1] && stream[3] == 20;
    uint id = 0;
    bool keep = false;
    if (good && lane < n) {
        id = stream[4 + lane];
        good = id < d;
        if (good) keep = table[2 + 5 * id] != 0 && table[2 + 5 * id + 1] != 0;
    }

    // Inclusive scan. A bad ID contributes bit 16. Even 64 such flags
    // can't wrap and the total can't carry out of its low 16 bits.
    prefix[lane] = good ? uint(keep) : 65536;
    GroupMemoryBarrierWithGroupSync();
    [unroll] for (uint step = 1; step < 64; step *= 2) {
        uint add = 0;
        if (lane >= step) add = prefix[lane - step];
        GroupMemoryBarrierWithGroupSync();
        prefix[lane] += add;
        GroupMemoryBarrierWithGroupSync();
    }

    uint count = prefix[63];
    if (lane == 0) args[1] = count <= 64 ? count : 0;
    if (count <= 64 && keep) {
        uint dst = 4 + 5 * (prefix[lane] - 1);
        [unroll] for (uint j = 0; j < 5; j++) args[dst + j] = table[2 + 5 * id + j];
    }
}
