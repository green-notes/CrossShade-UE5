// =============================================================================
// CrossShade-UE5: Native UE 5.4 Multi-Style Surface Shader (PCD3D_SM5)
// =============================================================================
// Master Material: M_CrossShade_Surface
//   ShadingModel:         MSM_DefaultLit
//   BlendMode:            BLEND_Opaque
//   TwoSided:             False
//   UsedWithSkeletalMesh: True
//   Static Switches:      0 (zero shader permutations across Material Instances)
//
// Supported ShadingMode values (branchless, zero static switches):
//   0 = TextureRamp     1D/2D ramp texture lookup on Half-Lambert + pre-step AO
//   1 = MultilayerMath  Anti-aliased RGB 1st, 2nd & 3rd shadow bands + colored border lift
//   2 = Wrapped         Smooth wrapped-diffuse falloff (soft plush/fur feel)
//   3 = Skin            RGB subsurface terminator wrap (warm R > G > B scatter)
//   5 = Flat            Uniform flat diffuse lighting (zero directional shadow step)
//   6 = Realistic       100% native UE 5.4 Deferred PBR + optional Rim/MatCap/Emission
//   7 = Cloth           Wrapped diffuse + grazing inverse-Fresnel velvet sheen
//
// Material Graph Wiring Summary:
//   - Normal (cycle-free, zero external MaterialFunctions):
//       FlatN = Normalize(Lerp(N.RGB, float3(0,0,1), 1.0 - NormalStrength))
//       MP_NORMAL <- FlatN
//       WorldNormal <- Normalize(TransformVector(Tangent -> World, FlatN))
//   - Stage 1a (SURFACE_MRO_PBR, CMOT_FLOAT4):
//       R = EffMetallic  -> MP_METALLIC
//       G = EffRoughness -> MP_ROUGHNESS
//       B = EffAO        -> MP_AMBIENT_OCCLUSION & Stage 1b
//       A = EffPBR       -> BaseColor mix & Stage 2
//   - Stage 1b (SURFACE_LIGHTMAP, CMOT_FLOAT4):
//       R = RampU -> Append(R, 0.5) -> RampTex.UVs
//       G = AORemap, B = LightMap, A = NdotL -> Stage 2
//   - Stage 1c (MATCAP_UV, CMOT_FLOAT2):
//       Upright UE5 Z-up spherical MatCap UV (with UE5 top-down V-flip) -> MatCap.UVs
//   - Stage 1d (SURFACE_ALBEDO, CMOT_FLOAT3):
//       Combines Bc * TintColor with optional MatCap Multiply/Replace -> BaseColor & Stage 2
//       MP_BASE_COLOR <- Albedo * EffPBR
//   - Stage 2 (SURFACE_SHADE, CMOT_FLOAT3):
//       Custom(CMOT_FLOAT3) -> MaterialExpressionEyeAdaptationInverse (pin "")
//                           -> Clamp(0.0, 500.0)
//                           -> MP_EMISSIVE_COLOR
// =============================================================================

float4 EvaluateSurfaceMROPBR(
    float3 MRO,
    float UseMRO,
    float MetallicValue,
    float RoughnessValue,
    float MetallicScale,
    float RoughnessScale,
    float PBRMix,
    float MetallicPBRBoost,
    float ShadingMode)
{
// BEGIN_CUSTOM_EXPR:SURFACE_MRO_PBR
float useMap = saturate(UseMRO);
float effMetallic = saturate(lerp(MetallicValue, MRO.r * MetallicScale, useMap));
float effRoughness = saturate(lerp(RoughnessValue, MRO.g * RoughnessScale, useMap));
float effAO = saturate(lerp(1.0, MRO.b, useMap));
float isRealistic = (ShadingMode >= 5.5 && ShadingMode < 6.5) ? 1.0 : 0.0;
float effPBR = max(saturate(PBRMix + effMetallic * MetallicPBRBoost), isRealistic);
return float4(effMetallic, effRoughness, effAO, effPBR);
// END_CUSTOM_EXPR:SURFACE_MRO_PBR
}

float4 EvaluateSurfaceLightMap(
    float3 WorldNormal,
    float3 AtmDir,
    float3 FallbackWorldDir,
    float AO,
    float UsePreStepAO,
    float AOShiftMin,
    float AOShiftMax,
    float RampOffset)
{
// BEGIN_CUSTOM_EXPR:SURFACE_LIGHTMAP
float3 N = normalize(WorldNormal);
float atmLen = length(AtmDir);
float3 L = (atmLen > 0.01) ? (AtmDir / atmLen) : normalize(FallbackWorldDir);
float aoDenom = max(AOShiftMax - AOShiftMin, 0.001);
float aoRemap = lerp(1.0, saturate((AO - AOShiftMin) / aoDenom), saturate(UsePreStepAO));
float ndotl = dot(N, L);
float lightMap = saturate(ndotl * 0.5 + 0.5) * aoRemap;
float rampU = clamp(lightMap + RampOffset, 0.002, 0.998);
return float4(rampU, aoRemap, lightMap, ndotl);
// END_CUSTOM_EXPR:SURFACE_LIGHTMAP
}

float3 EvaluateSurfaceAlbedo(
    float3 Bc,
    float3 TintColor,
    float3 MatCapRGB,
    float3 MatCapColor,
    float MatCapMultiply,
    float MatCapReplace)
{
// BEGIN_CUSTOM_EXPR:SURFACE_ALBEDO
float3 baseCol = Bc * TintColor;
float3 mc = MatCapRGB * MatCapColor;
float3 outCol = lerp(baseCol, baseCol * mc, saturate(MatCapMultiply));
outCol = lerp(outCol, mc, saturate(MatCapReplace));
return max(outCol, 0.0);
// END_CUSTOM_EXPR:SURFACE_ALBEDO
}

float3 EvaluateCrossShadeSurface(
    float3 Albedo,
    float3 WorldNormal,
    float3 CameraVec,
    float4 LightData,
    float3 AtmCol,
    float LightColorTintStrength,
    float OverallBrightness,
    float ShadingMode,
    float EffPBR,
    float3 RampRGB,
    float ShadowBorder,
    float ShadowBlur,
    float ShadowStrength,
    float3 ShadowColor,
    float3 ShadowBorderColor,
    float Shadow2ndBorder,
    float Shadow2ndBlur,
    float Shadow2ndStrength,
    float3 Shadow2ndColor,
    float Shadow3rdBorder,
    float Shadow3rdBlur,
    float Shadow3rdStrength,
    float3 Shadow3rdColor,
    float WrappedWrap,
    float WrappedGradStart,
    float WrappedGradEnd,
    float3 RimColor,
    float RimStrength,
    float RimWidth,
    float RimSharpness,
    float RimLightMask,
    float3 AntiRimColor,
    float AntiRimStrength,
    float3 MatCapRGB,
    float MatCapA,
    float3 MatCapColor,
    float MatCapAdd,
    float3 EmissiveTex,
    float3 EmissionColor,
    float EmissionStrength)
{
// BEGIN_CUSTOM_EXPR:SURFACE_SHADE
float3 N = normalize(WorldNormal);
float3 V = normalize(CameraVec);
float aoRemap = LightData.y;
float lightMap = LightData.z;
float ndotl = LightData.w;

// Compute screen-space derivatives unconditionally (avoid divergent-branch gradient warnings)
float fw = fwidth(lightMap);
float fresnelRaw = 1.0 - saturate(dot(N, V));
float fwRim = fwidth(fresnelRaw);

// Peak-normalized light color tint (stable across orders-of-magnitude light intensity shifts)
float colMax = max(max(AtmCol.r, AtmCol.g), AtmCol.b);
float3 keyTint = (colMax > 0.01)
    ? lerp(float3(1.0, 1.0, 1.0), AtmCol / colMax, saturate(LightColorTintStrength))
    : float3(1.0, 1.0, 1.0);

float sStr = saturate(ShadowStrength);
float3 shadowFloor = lerp(float3(1.0, 1.0, 1.0), ShadowColor, sStr);

// Mode 1: Multilayer Math (full RGB shadow & border lift + optional 2nd & 3rd shadow bands)
float borderMin = saturate(ShadowBorder - ShadowBlur * 0.5);
float borderMax = saturate(ShadowBorder + ShadowBlur * 0.5);
float t1 = saturate(smoothstep(borderMin - fw, borderMax + fw + 0.0001, lightMap));
float3 shadeStep = saturate(float3(t1, t1, t1) + ShadowBorderColor * (t1 * (1.0 - t1)));
float3 shadeMultilayer = lerp(shadowFloor, float3(1.0, 1.0, 1.0), shadeStep);

float b2Min = saturate(Shadow2ndBorder - Shadow2ndBlur * 0.5);
float b2Max = saturate(Shadow2ndBorder + Shadow2ndBlur * 0.5);
float t2 = saturate(smoothstep(b2Min - fw, b2Max + fw + 0.0001, lightMap));
float3 shadeBand2 = lerp(shadeMultilayer, Shadow2ndColor, saturate(Shadow2ndStrength) * sStr);
shadeMultilayer = lerp(shadeBand2, shadeMultilayer, t2);

float b3Min = saturate(Shadow3rdBorder - Shadow3rdBlur * 0.5);
float b3Max = saturate(Shadow3rdBorder + Shadow3rdBlur * 0.5);
float t3 = saturate(smoothstep(b3Min - fw, b3Max + fw + 0.0001, lightMap));
float3 shadeBand3 = lerp(shadeMultilayer, Shadow3rdColor, saturate(Shadow3rdStrength) * sStr);
shadeMultilayer = lerp(shadeBand3, shadeMultilayer, t3);

// Mode 0: TextureRamp (1D/2D ramp texture + optional shadow-end tint)
float rampLum = dot(RampRGB, float3(0.2126, 0.7152, 0.0722));
float3 rampTinted = RampRGB * lerp(ShadowColor, float3(1.0, 1.0, 1.0), saturate(rampLum));
float3 shadeRamp = lerp(float3(1.0, 1.0, 1.0), rampTinted, sStr);

// Mode 2: Wrapped Diffuse (smooth plush/fur/painterly terminator)
float wrapAmt = max(WrappedWrap, 0.0);
float wrapped = saturate((ndotl + wrapAmt) / (1.0 + wrapAmt));
float gStart = saturate(WrappedGradStart);
float gEnd = max(saturate(WrappedGradEnd), gStart + 0.001);
float wrapFactor = smoothstep(gStart, gEnd, wrapped) * aoRemap;
float3 shadeWrapped = lerp(shadowFloor, float3(1.0, 1.0, 1.0), wrapFactor);

// Mode 3: Skin (RGB subsurface wrap: warm scatter shifts R > G > B across the terminator)
float3 skinWrap = float3(wrapAmt + 0.35, wrapAmt + 0.14, wrapAmt);
float3 skinTerm = saturate((ndotl + skinWrap) / (1.0 + skinWrap));
float3 skinFactor = smoothstep(float3(gStart, gStart, gStart), float3(gEnd, gEnd, gEnd), skinTerm) * aoRemap;
float skinBell = saturate(4.0 * skinFactor.g * (1.0 - skinFactor.g));
float3 shadeSkin = lerp(shadowFloor, float3(1.0, 1.0, 1.0), saturate(skinFactor + ShadowBorderColor * (skinBell * 0.25)));

// Mode 7: Cloth (wrapped diffuse + grazing inverse-Fresnel velvet sheen)
float clothSheen = (fresnelRaw * fresnelRaw * fresnelRaw) * saturate(ndotl * 0.5 + 0.5) * aoRemap;
float3 shadeCloth = shadeWrapped + ShadowBorderColor * (clothSheen * 0.45);

// Select active shading curve (0=TextureRamp, 1=MultilayerMath, 2=Wrapped, 3=Skin, 5=Flat, 6=Realistic, 7=Cloth)
float3 shadeFactor = shadeMultilayer;
if (ShadingMode < 0.5)
{
    shadeFactor = shadeRamp;
}
else if (ShadingMode >= 1.5 && ShadingMode < 2.5)
{
    shadeFactor = shadeWrapped;
}
else if (ShadingMode >= 2.5 && ShadingMode < 3.5)
{
    shadeFactor = shadeSkin;
}
else if (ShadingMode >= 4.5 && ShadingMode < 6.5)
{
    shadeFactor = float3(1.0, 1.0, 1.0);
}
else if (ShadingMode >= 6.5)
{
    shadeFactor = shadeCloth;
}

// Hybrid PBR/Stylized diffuse band (goes to 0 when EffPBR == 1.0 in Realistic mode)
float3 stylizedDiffuse = Albedo * shadeFactor * keyTint * OverallBrightness * (1.0 - saturate(EffPBR));

// Rim lighting (light-side/omni + optional UTS Antipodean shadow-side rim)
float rimStart = saturate(1.0 - saturate(RimWidth));
float rimFeather = max((1.0 - saturate(RimSharpness)) * 0.5, 0.001) + fwRim;
float rimMask = smoothstep(rimStart - rimFeather, rimStart + rimFeather, fresnelRaw);
float rimLit = saturate(ndotl * 0.5 + 0.5);
float rimDirMask = lerp(1.0, rimLit, saturate(RimLightMask));
float3 rimContrib = RimColor * (rimMask * rimDirMask * max(RimStrength, 0.0))
                  + AntiRimColor * (rimMask * (1.0 - rimLit) * max(AntiRimStrength, 0.0));

// Additive spherical MatCap reflection highlight
float3 matcapAddContrib = (MatCapRGB * MatCapColor) * (max(MatCapAdd, 0.0) * MatCapA);

// Self-emission
float3 emission = EmissiveTex * EmissionColor * max(EmissionStrength, 0.0);

return max(stylizedDiffuse + rimContrib + matcapAddContrib + emission, 0.0);
// END_CUSTOM_EXPR:SURFACE_SHADE
}
