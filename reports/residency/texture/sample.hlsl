// One observable RGBA8 value per texel using the actual BC1 texture view.
cbuffer Shape : register(b0) { uint count; uint widthBlocks; uint mode; };
Texture2D<float4> image : register(t0);
RWByteAddressBuffer rgba : register(u0);

[numthreads(8, 8, 1)]
void main(uint3 id : SV_DispatchThreadID) {
    uint w = widthBlocks * 4;
    if (id.x >= w || id.y >= (count / widthBlocks) * 4) return;
    uint4 p = uint4(round(saturate(image.Load(int3(id.xy, 0))) * 255));
    rgba.Store((id.y * w + id.x) * 4, p.x | (p.y << 8) | (p.z << 16) | (p.w << 24));
}
