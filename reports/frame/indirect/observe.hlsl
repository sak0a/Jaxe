// Each triangle covers the center of exactly one texel. Two different
// vertex triples may target that texel. Last writer wins in draw order.
struct Pixel {
    float4 position : SV_Position;
    nointerpolation uint tag : TEXCOORD0;
};

Pixel vertex(uint v : SV_VertexID, uint i : SV_InstanceID) {
    Pixel p;
    uint triple = v / 3;
    float2 corner = v % 3 == 0 ? float2(0, 0)
                  : v % 3 == 1 ? float2(1, 0) : float2(0.5, 1);
    float2 cell = float2(triple % 8, i);
    p.position = float4((cell + corner) * 0.25 - 1, 0, 1);
    p.tag = 256 * (triple + 1) + i;
    return p;
}

uint pixel(Pixel p) : SV_Target {
    return p.tag;
}
