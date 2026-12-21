// =============================================================================
// CrossShade-UE5: Opaque Backface Inverted-Hull Outline (Solid, Tinted & WPO)
// =============================================================================
// Master Material: M_CrossShade_Outline
//   ShadingModel:         MSM_Unlit
//   BlendMode:            BLEND_Opaque
//   TwoSided:             False  (hardware backface culling hides front shell)
//   UsedWithSkeletalMesh: True
//   Static Switches:      0
//
// Features:
//   - Solid ink color (OutlineColor, default pure black)
//   - Base-color-tinted anime ink (OutlineTintMix blends toward Bc * OutlineTintDarken)
//   - Glowing/neon emissive outline boost (OutlineEmission)
//   - Optional live camera-distance-scaled WPO push (OutlineWPOStrength = 0.0 for
//     pre-baked Blender hulls, or > 0.0 in cm for zero-offset flipped shells using
//     skinned -VertexNormalWS * VertexColor.R)
//
// Material Graph Wiring Summary:
//   - Color Path:
//       OUTLINE_COLOR (CMOT_FLOAT3) -> MaterialExpressionEyeAdaptationInverse (pin "")
//                                   -> Clamp(0.0, 500.0)
//                                   -> MP_EMISSIVE_COLOR
//   - Optional Manual/GUI WPO Path:
//       UE 5.4 marks EMaterialProperty::MP_WorldPositionOffset as UMETA(Hidden) in
//       Editor Python, so build_materials.py builds the zero-WPO pre-extruded hull
//       path automatically. To add live camera-distance scaling in the UE5 Material
//       Editor GUI, paste OPTIONAL_OUTLINE_WPO into a Custom node wired to World
//       Position Offset (using WorldPosition with Exclude All Shader Offsets).
// =============================================================================

float3 EvaluateOutlineColor(
    float3 Bc,
    float3 OutlineColor,
    float OutlineTintMix,
    float OutlineTintDarken,
    float OutlineEmission)
{
// BEGIN_CUSTOM_EXPR:OUTLINE_COLOR
float3 tinted = Bc * saturate(OutlineTintDarken);
float3 baseInk = lerp(OutlineColor, tinted, saturate(OutlineTintMix));
return max(baseInk * (1.0 + max(OutlineEmission, 0.0)), 0.0);
// END_CUSTOM_EXPR:OUTLINE_COLOR
}

float3 EvaluateOptionalOutlineWPO(
    float3 VertexNormalWS,
    float VertexColorR,
    float3 WorldPosition,
    float3 CameraPosition,
    float OutlineWPOStrength,
    float OutlineMaxDistanceCm,
    float OutlineFixWidth)
{
// BEGIN_CUSTOM_EXPR:OPTIONAL_OUTLINE_WPO
float wpoCm = max(OutlineWPOStrength, 0.0);
float3 pushDir = -normalize(VertexNormalWS);
float distCm = distance(CameraPosition, WorldPosition);
float distScale = lerp(1.0, clamp(distCm / max(OutlineMaxDistanceCm, 1.0), 0.0, 1.0), saturate(OutlineFixWidth));
return pushDir * (wpoCm * saturate(VertexColorR) * distScale);
// END_CUSTOM_EXPR:OPTIONAL_OUTLINE_WPO
}
