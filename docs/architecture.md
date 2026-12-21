# Architecture & Shading Math

This document explains how **CrossShade-UE5** implements multi-style stylized and hybrid-PBR shading (`TextureRamp`, `Multilayer Math` with up to 3 shadow bands, `Wrapped`, `Skin`, `Flat`, `Realistic`, and `Cloth`), alpha-clipped cutout & two-sided cloth (`M_CrossShade_Masked`), Rim & Antipodean Rim lighting, upright spherical MatCaps, and watertight inverted-hull outlines inside **Unreal Engine 5 (`5.0–5.9`)** across both standard **Legacy (`MSM_DefaultLit` / `MSM_Unlit`)** and native **UE 5.7–5.9 Substrate (`MP_FRONT_MATERIAL`)** pipelines without engine C++ edits or custom shading models.

---

## 1. Hybrid Deferred PBR + Exposure-Compensated Stylized Architecture

In Unreal Engine 5 Deferred Rendering, standard lit materials (`MSM_DefaultLit` in Legacy mode, or `SubstrateSlabBSDF` in Substrate mode) evaluate direct lighting and image-based reflections after the G-Buffer pass using GGX PBR and ACES filmic tone mapping. Hard-edged cel bands, custom ramps, and artistic shadow tinting are difficult to drive through `BaseColor` / `Diffuse Albedo` alone without modifying engine shaders (`ShadingModels.ush`).

`M_CrossShade_Surface` solves this with a **unified `BaseColor` + `EmissiveColor` split** on a stock `MSM_DefaultLit` opaque material with **zero static switches**:

```text
effMetallic  = saturate(lerp(MetallicValue,  MRO.R * MetallicScale,  saturate(UseMRO)))
effRoughness = saturate(lerp(RoughnessValue, MRO.G * RoughnessScale, saturate(UseMRO)))
effAO        = saturate(lerp(1.0,            MRO.B,                  saturate(UseMRO)))
effPBR       = max(saturate(PBRMix + effMetallic * MetallicPBRBoost), (ShadingMode >= 5.5 && ShadingMode < 6.5) ? 1.0 : 0.0)

Albedo       = MatCapBlend(Bc * TintColor)
BaseColor    = Albedo * effPBR
Emissive     = clamp(EyeAdaptationInverse(StylizedDiffuse * (1 - effPBR) + Rim + MatCapAdd + Emission), 0, 500)
```

### Why One Unified Hybrid Architecture?

- **Stylized modes (`PBRMix = 0.08..0.15`)**: 85–92% of surface energy comes from deterministic artist-controlled shading (`Multilayer Math`, `TextureRamp`, `Wrapped`, or `Flat`), while the remaining 8–15% routed through `BaseColor` receives real dynamic cast shadows, local point/spot lights, and subtle specular cues.
- **Full `Realistic` PBR (`ShadingMode = 6`)**: `effPBR` automatically snaps to `1.0`, sending 100% of `Albedo` through UE5's native Deferred PBR pipeline (dynamic shadows, real-time point/spot lights, sky/IBL reflections, metallic/roughness, normal maps, AO) while **still** letting you layer Rim Lighting, additive MatCaps, and Emission on top via exposure-compensated `EmissiveColor`.
- **Safe MRO omission (`UseMRO = 0.0`)**: UE5's built-in `/Engine/EngineMaterials/BaseFlattenLinearColor` default texture holds `(0.5, 0.5, 0.5)`. Keeping `UseMRO = 0.0` by default routes clean scalar `MetallicValue = 0.0`, `RoughnessValue = 0.5`, and `AO = 1.0` whenever a Material Instance does not supply a packed `MRO` map. When separate Unity Metallic, Smoothness/Roughness, and AO textures are present, pack them offline into linear 8-bit RGB (`R=Metallic, G=Roughness, B=AO`) with `tools/pack_mro.py` and set `UseMRO = 1.0`.
- **Selective metallic boost (`MetallicPBRBoost`)**: On stylized materials containing metal hardware encoded in `MRO.R`, `effPBR` rises automatically on metallic pixels while keeping skin/fur/cloth crisp toon.

### Alpha-Clipped Cutout & Two-Sided Cloth (`M_CrossShade_Masked`)

`M_CrossShade_Masked` shares the exact same 4 surface HLSL blocks (`SURFACE_MRO_PBR`, `SURFACE_LIGHTMAP`, `SURFACE_ALBEDO`, `SURFACE_SHADE`) and `MATCAP_UV` on an `MSM_DefaultLit` / `BLEND_Masked` / `TwoSided = True` master (`opacity_mask_clip_value = 0.5`, `0` static switches):

```text
OpacityMask   = (Bc.A - AlphaCutoff) + 0.5   -> MP_OPACITY_MASK
ShadingNormal = WorldNormal * TwoSidedSign   -> SURFACE_LIGHTMAP, MATCAP_UV, SURFACE_SHADE
```

- **Per-instance cutoff (`AlphaCutoff`, default `0.5`)**: Because UE5 clips wherever `OpacityMask < opacity_mask_clip_value (0.5)`, pixels clip cleanly whenever `Bc.A < AlphaCutoff` (for eyelashes, hair cards, lace, and foliage). Setting `AlphaCutoff = 0.0` maps `Bc.A ∈ [0, 1]` to `[0.5, 1.5]`, rendering 100% opaque two-sided cloth/capes with zero clipping and zero static switches.
- **Correct backface shading (`MaterialExpressionTwoSidedSign`)**: Multiplying `WorldNormal` by `TwoSidedSign` (`+1` frontface, `-1` backface) ensures custom cel shading, Rim Lighting, and MatCap reflections orient outward on backfaces, while `MP_NORMAL` receives the unflipped tangent normal because UE5's Deferred Base Pass flips `MP_NORMAL` automatically when `TwoSided = True`.
- **Example preset:** See `ue5/examples/preset_masked_cutout.json` (`MI_Char_EyelashesCutout`, `MI_Char_HairCardsCutout`, `MI_Char_CapeTwoSided`).

### Native UE 5.7–5.9 Substrate Backend (`"material_backend": "auto" | "legacy" | "substrate"`)

In Unreal Engine 5.7–5.9, projects can run in either **Legacy** mode (`r.Substrate = 0`, still the default in UE 5.9 Blank and Game templates) or **Substrate** mode (`r.Substrate = 1`, enabled in ArchVis/Automotive/PhotoStudio templates or via `[/Script/Engine.RendererSettings] r.Substrate=True`):
- When `r.Substrate == 0`, connections to `MP_FRONT_MATERIAL` are ignored by Unreal, so materials must wire traditional `MP_BASE_COLOR`, `MP_METALLIC`, `MP_ROUGHNESS`, `MP_NORMAL`, `MP_EMISSIVE_COLOR`, `MP_OPACITY`, and `MP_OPACITY_MASK` root pins.
- When `r.Substrate == 1`, legacy root pins undergo automatic Legacy-to-Substrate conversion, which emits FXC crash/fallback diagnostics (`error X3508: 'CalcPixelMaterialInputs': output parameter 'PixelMaterialInputs' not completely initialized`) under `PCD3D_SM5`. Wiring native Substrate BSDF nodes directly to `MP_FRONT_MATERIAL` compiles with **0 errors, 0 warnings, 0 FXC/DXC diagnostics, and 0 static switches**.

`ue5/build_materials.py` handles both modes seamlessly via `"material_backend": "auto"` (or `--material-backend {auto,legacy,substrate}`), querying `r.Substrate` at runtime via `unreal.SystemLibrary.get_console_variable_int_value("r.Substrate")`:

- **`M_CrossShade_Surface` & `M_CrossShade_Masked` (Substrate):**
  ```text
  (Albedo * effPBR, effMetallic) ──► SubstrateMetalnessToDiffuseAlbedoF0 ("BaseColor", "Metallic")
                                        ├── "DiffuseAlbedo" ──► SubstrateSlabBSDF ("Diffuse Albedo")
                                        └── "F0"            ──► SubstrateSlabBSDF ("F0")
  effRoughness / TangentNormal / Clamp(EyeAdaptationInverse(Shade)) ──► SubstrateSlabBSDF ("Roughness", "Normal", "Emissive Color")
  SubstrateSlabBSDF ──► MP_FRONT_MATERIAL   (+ effAO -> MP_AMBIENT_OCCLUSION, + OpacityMask -> MP_OPACITY_MASK on Masked)
  ```
- **`M_CrossShade_Outline` (Substrate):** Routes `Clamp(EyeAdaptationInverse(Outline), 0, 500)` into `MaterialExpressionSubstrateUnlitBSDF` (`"EmissiveColor"`) -> `MP_FRONT_MATERIAL`.
- **`M_CrossShade_Visor` (Substrate, `BLEND_Translucent`):** Routes premultiplied `EmissiveColor = Clamp(EyeAdaptationInverse(Visor), 0, 500) * Clamp(OpacityVal, 0, 1)` and `TransmittanceColor = 1 - Clamp(OpacityVal, 0, 1)` directly into `MaterialExpressionSubstrateUnlitBSDF` (`"EmissiveColor"`, `"TransmittanceColor"`) -> `MP_FRONT_MATERIAL`. *(Note: `MaterialExpressionSubstrateWeight` is intentionally avoided on `BLEND_TRANSLUCENT` because wrapping `SubstrateUnlitBSDF` in `SubstrateWeight` triggers a DXC `Substrate.ush` array-index compile error in UE 5.9.)*

---

## 2. Multi-Style Shading Modes (`ue5/hlsl/crossshade_surface.hlsl`)

### 2.1 Live Directional Light + Local-Space Fallback

```hlsl
float atmLen = length(AtmDir);
float3 L = (atmLen > 0.01) ? (AtmDir / atmLen) : normalize(FallbackWorldDir);
```

- **`SkyAtmosphereLightDirection(0)` (`AtmDir`)**: Any `DirectionalLightComponent` with `bAtmosphereSunLight = True` (index `0`) populates the scene view's atmosphere sun uniforms even in levels without a `SkyAtmosphereComponent`.
- **Character-local fallback**: In menus, garages, or indoor scenes without an atmosphere sun (`atmLen <= 0.01`), `FallbackLightDir` transformed via `TransformVector(Local -> World)` anchors the key light consistently relative to the character.

### 2.2 Peak-Normalized Light Color Tinting

Directional light intensities can span orders of magnitude across levels (`0.05` in dark night stages up to `50.0+` outdoors). Extracting only the peak-normalized hue preserves stage atmosphere without blowing out or crushing brightness:

```hlsl
float colMax = max(max(AtmCol.r, AtmCol.g), AtmCol.b);
float3 keyTint = (colMax > 0.01)
    ? lerp(float3(1.0, 1.0, 1.0), AtmCol / colMax, saturate(LightColorTintStrength))
    : float3(1.0, 1.0, 1.0);
```

- **UE 5.0–5.9 atmosphere color compatibility:** `ue5/build_materials.py` feeds `AtmCol` using `MaterialExpressionSkyAtmosphereLightIlluminanceOnGround` (`light_index = 0`) on UE 5.4–5.9, automatically falling back to `MaterialExpressionSkyAtmosphereLightIlluminance` (`light_index = 0`) on UE 5.0–5.3 (or a white `Constant3Vector(1, 1, 1)` if neither expression is available).

### 2.3 Pre-Step Ambient Occlusion Remap

```hlsl
float aoDenom = max(AOShiftMax - AOShiftMin, 0.001);
float aoRemap = lerp(1.0, saturate((AO - AOShiftMin) / aoDenom), saturate(UsePreStepAO));
float lightMap = saturate(ndotl * 0.5 + 0.5) * aoRemap;
```

Multiplying remapped AO into Half-Lambert **before** stepping forces baked cavity creases (under hair bangs, fur tufts, collars) cleanly across `ShadowBorder`.

### 2.4 All 7 Branchless Shading Curves

Screen-space derivatives (`fw = fwidth(lightMap)`, `fwRim = fwidth(fresnelRaw)`) are always evaluated unconditionally before selecting the active curve:

1. **Mode 0 — `TextureRamp`**: Samples `RampTex` at `(clamp(lightMap + RampOffset, 0.002, 0.998), 0.5)` and optionally tints the shadow end with `ShadowColor` RGB.
2. **Mode 1 — `Multilayer Math`**: Anti-aliased smoothstep (`ShadowBorder ± ShadowBlur * 0.5 ± fw`) with full RGB `ShadowColor` and `ShadowBorderColor` quadratic midpoint lift (`t + ShadowBorderColor * t * (1 - t)`), plus optional **2nd and 3rd** deep shadow bands (`Shadow2nd*` and `Shadow3rd*`, e.g. lilToon `_Shadow3rdColor`).
3. **Mode 2 — `Wrapped`**: Smooth wrapped diffuse `saturate((ndotl + WrappedWrap) / (1 + WrappedWrap))` remapped across `[WrappedGradStart, WrappedGradEnd]` and tinted toward RGB `ShadowColor`.
4. **Mode 3 — `Skin`**: RGB subsurface terminator wrap shifting `(R, G, B)` wrap offsets by `(+0.35, +0.14, +0.0)` with warm terminator glow (`ShadowBorderColor * skinBell * 0.25`) so skin shadows stay warm without extra texture samplers.
5. **Mode 5 — `Flat`**: `shadeFactor = (1, 1, 1)` — uniform flat diffuse lighting.
6. **Mode 6 — `Realistic`**: Forces `EffPBR = 1.0`, delegating 100% of diffuse/specular to UE5's native `MSM_DefaultLit` PBR G-Buffer pass while preserving Rim, additive MatCap, and Emission.
7. **Mode 7 — `Cloth`**: Wrapped diffuse plus grazing inverse-Fresnel velvet sheen (`(1 - N·V)^3 * HalfLambert * aoRemap * ShadowBorderColor * 0.45`) for fabrics, capes, and plush materials.

### 2.5 Rim Lighting, Antipodean Rim & Opaque MatCap

- **Rim & Antipodean Rim Lighting** use anti-aliased `smoothstep` on `1 - saturate(dot(N, V))` controlled by `RimWidth` and `RimSharpness` (`0` = soft Fresnel, `1` = crisp anime step), optionally masked to the lit side via `RimLightMask` — plus optional shadow-side Antipodean rim (`AntiRimStrength`, `AntiRimColor`, masked by `1 - rimLit`) for UTS2/UTS3 parity.
- **Opaque MatCap** shares the exact same upright Z-up spherical projection (`MATCAP_UV`) using the normal-mapped `WorldNormal`, supporting `MatCapMultiply`, `MatCapReplace` (shared with `BaseColor`), and additive `MatCapAdd`.

---

## 3. Exposure Compensation (`EyeAdaptationInverse`) & UE5 Python Pin Rule

Unreal Engine 5 applies scene eye adaptation to `EmissiveColor`. Wrapping emissive outputs in `MaterialExpressionEyeAdaptationInverse` followed by `Clamp(0.0, 500.0)` keeps stylized luminance steady across extreme exposure ranges (wired to `MP_EMISSIVE_COLOR` in Legacy mode, or `SubstrateSlabBSDF` `"Emissive Color"` / `SubstrateUnlitBSDF` `"EmissiveColor"` in Substrate mode):

```text
CustomHLSL (RGB) -> MaterialExpressionEyeAdaptationInverse ("") -> Clamp(0.0, 500.0) -> Emissive Output
```

> **Critical UE 5.0–5.9 Python API Gotcha:** `unreal.MaterialEditingLibrary.connect_material_expressions` accepts `""` (empty string) as the first destination pin for `MaterialExpressionEyeAdaptationInverse` across UE 5.0–5.9, whereas passing `"LightValue"` silently returns `False` without raising an exception on UE 5.4–5.9 (UE 5.9 exposes the internal pin name as `"LightValueInput"`). `ue5/build_materials.py` asserts every connection return value and always wires `""`.

---

## 4. Cycle-Free Tangent-to-World Normal Graph

Reading `PixelNormalWS` in a material that also writes `MP_NORMAL` (or `SubstrateSlabBSDF.Normal` with tangent-space normals enabled) creates a compiler cycle in UE5. `M_CrossShade_Surface` computes flattened tangent normals inline with zero external `MaterialFunction` imports:

```text
N (Normal Map) ──► Lerp(N, (0,0,1), 1 - NormalStrength) ──► Normalize ──┬──► MP_NORMAL
                                                                         └──► Transform(Tangent -> World) ──► Normalize ──► WorldNormal
```

> **Unity OpenGL (`+Y`) vs. UE5 DirectX (`-Y`) Normal Maps:** Unity tangent-space normal maps use OpenGL `+Y` green channels, while Unreal Engine 5 expects DirectX `-Y`. Either set `"flip_green_channel": true` on the texture entry in your `build_materials.py` preset JSON (sets UE5's native `flip_green_channel` import flag without modifying the source PNG), or pre-invert the green channel offline via `python tools/pack_mro.py --flip-normal-y Normal_GL.png --normal-output Normal_DX.png`.

---

## 5. Left-Handed Z-Up Upright Spherical MatCap (`M_CrossShade_Visor` & `M_CrossShade_Surface`)

Unreal Engine 5 uses a **left-handed Z-up** coordinate system (`+X` forward, `+Y` right, `+Z` up) and **top-down Texture2D UVs** (`V = 0` at top, `V = 1` at bottom).

Given `V = CameraVectorWS = normalize(CameraPos - WorldPos)` (pointing toward the camera):

```hlsl
float3 vv = normalize(V);
float3 vn = normalize(N);
float3 upRef = (abs(vv.z) < 0.999) ? float3(0.0, 0.0, 1.0) : float3(0.0, 1.0, 0.0);
float3 worldViewUp = normalize(upRef - vv * dot(vv, upRef));
float3 worldViewRight = normalize(cross(vv, worldViewUp));
return saturate(float2(dot(worldViewRight, vn) * 0.5 + 0.5, 0.5 - dot(worldViewUp, vn) * 0.5));
```

- **Screen-right handedness (`cross(vv, worldViewUp)`)**: When looking along `+X` (`V = (-1, 0, 0)`, `worldViewUp = (0, 0, 1)`), `cross((-1,0,0), (0,0,1)) = (0, +1, 0)` = UE5 `+Y` (screen right), mapping right-facing normals to `U = 1.0`.
- **UE5 top-down V-flip (`0.5 - dot(worldViewUp, vn) * 0.5`)**: Upward-facing normals (`+Z`) sample `V = 0.0` (top of the MatCap image) and downward-facing normals (`-Z`) sample `V = 1.0` (bottom), keeping asymmetric sky/studio MatCaps right-side up.
- **Pole NaN guard**: When looking straight down/up (`abs(vv.z) >= 0.999`), `upRef` switches smoothly to `(0, 1, 0)`.

---

## 6. Watertight Inverted-Hull Outlines (`blender/build_inverted_hull_outline.py` & `M_CrossShade_Outline`)

### Blender Hull Generation
1. **Angle-weighted welded smooth normals**: Accumulates Newell polygon normals weighted by corner angle into spatial buckets (`weld_tolerance`), ensuring coincident vertices across UV seams and hard edges share an identical outward extrusion direction.
2. **Crevice & interior masking**: Supports bone-weight prefix masking (eyelids, lips, mouth, teeth, tongue), open-boundary BFS hop fade-outs, and small interior island exclusion; fully masked polygons are omitted to prevent Z-fighting.
3. **Explicit `width_unit` (`cm` vs `m`)**: Widths authored in centimeters scale by `1.0` in UE5 cm-scale scenes (`--width-unit cm --fbx-scale 0.01`) or `0.01` in standard Blender meter-scale scenes (`--width-unit m --fbx-scale 1.0`).
4. **Skinned WPO metadata**: Writes `-N_smooth` into outline custom split normals (so `-VertexNormalWS` in UE5 is the bone-skinned watertight outward vector) and stores normalized per-slot/masked outline weight in `VertexColor.R`.

### UE5 Outline Material (`M_CrossShade_Outline`)
- **Solid, tinted, or emissive ink**: `lerp(OutlineColor, Bc * OutlineTintDarken, OutlineTintMix) * (1 + OutlineEmission)`, routed through `EyeAdaptationInverse("") -> Clamp(0, 500)` into `MP_EMISSIVE_COLOR` (Legacy) or `SubstrateUnlitBSDF` -> `MP_FRONT_MATERIAL` (Substrate).
- **Pre-baked default + optional GUI WPO**: UE5 hides `EMaterialProperty::MP_WorldPositionOffset` (`UMETA(Hidden)`) from Editor Python, so `build_materials.py` ships the zero-WPO pre-extruded hull material automatically. For live camera-distance thickness scaling in the UE5 Material Editor GUI, wire the `OPTIONAL_OUTLINE_WPO` snippet in `ue5/hlsl/crossshade_outline.hlsl` to `World Position Offset` (using `WorldPosition` set to `Exclude All Shader Offsets`).

---

## 7. Multi-Shader Unity `.mat` Normalization (`tools/extract_unity_mat_preset.py`)

CrossShade-UE5 normalizes serialized Unity `.mat` YAML properties from multiple VRChat/Unity shader ecosystems into the same unified 4-master UE5 schema (`surface`, `masked`, `visor`, `outline`) using pure Python stdlib:

- **Per-material detection (`--shader auto`)**: Inspects resolved `.meta` shader paths, known shader GUIDs / built-in `fileID`s (including lilToon `lts_o` / `lts_cutout` / `lts_cutout_o` variants and Unity Standard `fileID: 46`), `m_ValidKeywords`, and distinctive `m_SavedProperties` fingerprints to select among `poiyomi`, `liltoon`, `uts`, `scss`, `mochie`, `standard` (plus lightweight `auto` support for XSToon 3.0 and Arktoon), or respects an explicit `--shader <profile>` override.
- **Automatic Cutout & Two-Sided routing (`M_CrossShade_Masked`)**:
  - **Cutout / Alpha-Clipped** materials (`_Mode == 1`, `_TransparentMode in {1, 5}`, `lts_cutout*` GUIDs, UTS `_ClippingMode >= 0.5`, Mochie `_BlendMode == 1`, URP `_AlphaClip >= 0.5`, `_ALPHATEST_ON`, or `RenderType == TransparentCutout`) route to `master: "masked"` with `AlphaCutoff` mapped from `_Cutoff` (or `_Clipping_Level` on UTS, default `0.5`).
  - **Two-Sided Opaque** materials with an explicit `_Cull <= 0.5` (or `_CullMode <= 0.5` on UTS) when neither cutout nor translucent route to `master: "masked"` with `AlphaCutoff = 0.0`, while standard single-sided opaque materials remain on `master: "surface"`.
- **Color space conversion**: Converts all Unity sRGB material colors (`_Color`, `_BaseColor`, `_ShadowColor`, `_RimColor`, `_LineColor`, `_EmissionColor`, etc.) into linear RGB via IEC 61966-2-1 for UE5 vector parameters.
- **Outline width unit normalization**: Stores Blender outline widths consistently in centimeters inside `outline_config.json` (`1:1` cm for Poiyomi `_LineWidth`, lilToon `_OutlineWidth`, and SCSS `_outline_width`; `× 0.1` mm→cm for UTS2/UTS3 `_Outline_Width`; `_OutlineThicc * _OutlineMult` for Mochie Uber).
- **Roughness vs. Smoothness & packed maps**: Correctly distinguishes Unity Smoothness (`Roughness = 1 - Smoothness` in Standard, URP Lit, and Mochie Standard with `_SmoothnessToggle=1`) from direct Roughness (Mochie Uber `_Glossiness` when `_UseSmoothMap=0`), and emits explicit conversion warnings whenever separate AO/Metallic/Roughness/Occlusion maps need offline linear `MRO` packing via `tools/pack_mro.py` (including Mochie `_PackedMap`'s `R=AO, G=Rough, B=Metal` channel swap) or when `_BumpMap`/`_NormalMap` requires OpenGL→DirectX green-channel inversion.
