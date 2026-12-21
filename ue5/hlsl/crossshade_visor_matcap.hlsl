// =============================================================================
// CrossShade-UE5: Upright Z-Up Spherical MatCap + Fresnel Translucent Visor
// =============================================================================
// Master Material: M_CrossShade_Visor
//   ShadingModel:         MSM_Unlit
//   BlendMode:            BLEND_Translucent
//   TwoSided:             False
//   UsedWithSkeletalMesh: True
//   Static Switches:      0
//
// Coordinate & UV Convention (UE5 Left-Handed Z-Up, Texture2D V=0 at top):
//   - V = CameraVectorWS = normalize(CameraPos - WorldPos) (points toward camera)
//   - WorldUp = (0, 0, 1) with zenith/nadir pole NaN guard (abs(V.z) < 0.999)
//   - worldViewUp    = normalize(upRef - V * dot(V, upRef))
//   - worldViewRight = normalize(cross(V, worldViewUp))   // UE5 LH screen-right
//   - U = dot(worldViewRight, N) * 0.5 + 0.5              // +right -> U=1
//   - V = 0.5 - dot(worldViewUp, N) * 0.5                 // +up    -> V=0 (top of Texture2D)
//
// Material Graph Wiring Summary:
//   - Stage 1 (MATCAP_UV, CMOT_FLOAT2 -> MatCap.UVs):
//       Shared between M_CrossShade_Visor (VertexNormalWS) and M_CrossShade_Surface (WorldNormal).
//       MatCap texture should use AddressX = TA_Clamp, AddressY = TA_Clamp, sRGB = True.
//   - Stage 2 (VISOR_COMBINE, CMOT_FLOAT3 -> EyeAdaptationInverse("") -> Clamp(0, 500) -> MP_EMISSIVE_COLOR):
//       Combines tinted base albedo, additive MatCap reflection highlight, and grazing Fresnel rim.
//   - Opacity:
//       MP_OPACITY <- OpacityVal (ScalarParameter)
// =============================================================================

float2 ComputeUprightMatCapUV(float3 V, float3 N)
{
// BEGIN_CUSTOM_EXPR:MATCAP_UV
float3 vv = normalize(V);
float3 vn = normalize(N);
float3 upRef = (abs(vv.z) < 0.999) ? float3(0.0, 0.0, 1.0) : float3(0.0, 1.0, 0.0);
float3 worldViewUp = normalize(upRef - vv * dot(vv, upRef));
float3 worldViewRight = normalize(cross(vv, worldViewUp));
return saturate(float2(dot(worldViewRight, vn) * 0.5 + 0.5, 0.5 - dot(worldViewUp, vn) * 0.5));
// END_CUSTOM_EXPR:MATCAP_UV
}

float3 EvaluateCrossShadeVisor(
    float3 Bc,
    float3 TintColor,
    float3 MatCapRGB,
    float MatCapA,
    float MatCapAddToLight,
    float OverallBrightness,
    float3 FresnelColor,
    float FresnelRimStrength,
    float3 N,
    float3 V)
{
// BEGIN_CUSTOM_EXPR:VISOR_COMBINE
float3 vv = normalize(V);
float3 vn = normalize(N);
float3 baseCol = Bc * TintColor;
float fresnel = pow(1.0 - saturate(dot(vn, vv)), 3.0) * max(FresnelRimStrength, 0.0);
float3 outCol = baseCol * OverallBrightness
              + MatCapRGB * baseCol * max(MatCapAddToLight, 0.0) * MatCapA
              + FresnelColor * fresnel;
return max(outCol, 0.0);
// END_CUSTOM_EXPR:VISOR_COMBINE
}
