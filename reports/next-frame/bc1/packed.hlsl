// Both layouts store endpoint residues modulo 32, 64, 32 in a single word.
// Define SPLIT to move the two byte distances per row into a separate plane.
cbuffer Shape : register(b0) { uint count; };
ByteAddressBuffer src : register(t0);
RWByteAddressBuffer dst : register(u0);

uint2 readRow(uint i, uint component) {
#ifdef SPLIT
    uint data = src.Load(i * 8 + component * 4);
    uint pair = src.Load((count + 256) * 8 + (i >> 1) * 4);
    return uint2(data, (pair >> (16 * (i & 1) + 8 * component)) & 255);
#else
    uint2 row = src.Load2(i * 12 + component * 4);
    if (component == 0) return uint2(row.x, row.y & 255);
    return uint2(row.y, row.x >> 8);
#endif
}

uint3 unpack(uint x) { return uint3(x >> 11, x >> 5, x) & uint3(31, 63, 31); }
uint rgb565(uint3 v) { return ((v.x & 31) << 11) | ((v.y & 63) << 5) | (v.z & 31); }

[numthreads(64, 1, 1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (id.x >= count) return;
    uint i = id.x + 256;
#ifdef SWAR
    uint pair = 0;
#else
    uint3 a = 0, b = 0;
#endif
    [loop] for (uint j = 0; j < 64; ++j) {
        uint2 v = readRow(i, 0);
#ifdef SWAR
        // Mask off the six high bits so no sum can carry across a field.
        // Restore those bits modulo two, including each sum's own carry.
        const uint H = 0x84108410u;
        pair = ((pair & ~H) + (v.x & ~H)) ^ ((pair ^ v.x) & H);
#else
        a += unpack(v.x);
        b += unpack(v.x >> 16);
#endif
        if (!v.y) break;
        i -= v.y;
    }
    uint ix = 0;
    i = id.x + 256;
    [loop] for (uint k = 0; k < 64; ++k) {
        uint2 v = readRow(i, 1);
        ix = ((ix & 0x55555555u) + (v.x & 0x55555555u)) ^ ((ix ^ v.x) & 0xaaaaaaaau);
        if (!v.y) break;
        i -= v.y;
    }
    uint code = ((ix >> 1) & 0x55555555u) | ((ix ^ (ix << 1)) & 0xaaaaaaaau);
#ifndef SWAR
    uint pair = rgb565(a) | (rgb565(b) << 16);
#endif
    dst.Store2(id.x * 8, uint2(pair, code));
}
