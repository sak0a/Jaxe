// Invert the thin GFX10 S and D patterns for complete BC1 tiles.
// The CPU rejects padded mip, depth, array, pipe-XOR and size mismatches.
uint linearBlock(uint srcBlock, uint swz, uint pitch) {
    if (swz == 0) return srcBlock;
    uint x = srcBlock & 1;
    uint y = (srcBlock >> 1) & 1;
    if (swz & 1) {
        x |= (srcBlock >> 2) & 6;
        y |= (srcBlock >> 1) & 2;
    } else {
        x |= (srcBlock >> 1) & 6;
        y |= (srcBlock >> 3) & 2;
    }
    // A 256 B microtile has 8 by 4 BC1 blocks. Larger tiles interleave Y then X.
    uint levels = (swz - 1) & 12;
    levels >>= 1;
    [unroll] for (uint j = 0; j < 4; ++j) {
        if (j < levels) {
            y |= ((srcBlock >> (5 + 2*j)) & 1) << (j+2);
            x |= ((srcBlock >> (6 + 2*j)) & 1) << (j+3);
        }
    }
    uint tile = srcBlock >> (5 + 2 * levels);
    uint tilesWide = pitch >> (levels + 3);
    x += (tile % tilesWide) << (levels + 3);
    y += (tile / tilesWide) << (levels + 2);
    return y * pitch + x;
}
