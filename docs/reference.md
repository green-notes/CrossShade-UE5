# CrossShade-UE5 Technical Reference

Detailed shader conversion matrix, Unreal Engine 5 (`5.0–5.9`) Legacy & Substrate compatibility, verified UE 5.4.4 (`PCD3D_SM5`) & UE 5.9.0 footprints, material parameter tables, CLI flags, and repository map for engineers and AI coding agents.

> Looking for an LLM-optimized summary or repo rules? See [`llms.txt`](../llms.txt), [`AGENTS.md`](../AGENTS.md), [`skills/crossshade-ue5/SKILL.md`](../skills/crossshade-ue5/SKILL.md), and the Draft 2020-12 JSON Schemas in [`schemas/`](../schemas/).

---

## 1. Supported Unity / VRChat Shader Matrix

`tools/extract_unity_mat_preset.py` (`crossshade-extract`) auto-detects per `.mat` file (`--shader auto`), converts sRGB colors to linear via IEC 61966-2-1, deterministically sanitizes non-ASCII/Japanese asset names without collisions, routes Cutout & Two-Sided (`_Cull == 0`) materials to `M_CrossShade_Masked`, translucent glass to `M_CrossShade_Visor`, auto-populates `textures_to_import` with `"flip_green_channel": true` on resolved normal maps (`--unity-project`), optionally auto-packs linear `MRO` maps (`--pack-textures-dir`), and supports per-slot outline MIs (`--per-slot-outlines`).

| Source Shader | `--shader` | Shading, Cutout/Two-Sided & Outline Support | Notes & Warnings |
|---|---|---|---|
| **Poiyomi Toon 9.3 / 10.x** | `poiyomi` | 7 native `_LightingMode` curves (`0` Ramp, `1` Multilayer, `2` Wrapped, `3` Skin, `5` Flat, `6` Realistic, `7` Cloth; `4` ShadeMap & `8` SDF approximate to Multilayer), 2nd shadow, Rim (`_RimSharpness` / `_RimBlur` / `_RimLightColor`), MatCap, Emission, cm outlines (`_LineWidth`), Cutout & `_Cull=0` -> `masked`, Translucent -> `visor`. | Warns on AudioLink, Fur, GrabPass, ShadeMap/SDF approximation, and manual PBR/Normal steps if `--unity-project`/`--pack-textures-dir` are omitted. |
| **lilToon 1.x / 2.x** | `liltoon` | Official shader GUID detection (incl. `lts_o` / `lts_cutout_o`), 1st, 2nd & 3rd shadow bands (`_Shadow3rdColor`), affine `_ShadowAOShift`, Rim, MatCap 0-3 & Lite, Emission, cm outlines (`_OutlineWidth`), Cutout & `_Cull=0` -> `masked`, Transparent/Gem -> `visor`. | Warns on Fur, Glitter, AudioLink, and manual MRO/Normal steps if auto-pack flags are omitted. |
| **UTS2 / UTS3 (Unity-Chan Toon)** | `uts` | 1st & 2nd shade steps/feathers, Rim & Antipodean shadow-side Rim (`_Add_Antipodean_RimLight` / `_Ap_RimLightColor`), MatCap, Emission, `mm -> cm` outline (`_Outline_Width * 0.1`) with base tint, Cutout (`_ClippingMode`) & `_Cull=0`/`_CullMode=0` -> `masked`, TransClipping -> `visor`. | Warns on separate shade albedo textures (`_1st_ShadeMap`, `_2nd_ShadeMap`), and manual MRO/Normal steps if auto-pack flags are omitted. |
| **Silent's Cel Shading (SCSS)** | `scss` | Crosstone (`Mode=1`) & Lightramp (`Mode=0`), Fresnel Rim, MatCap, Emission, cm `_outline_width` with Tinted/Colored `_OutlineMode`, Cutout & `_Cull=0` -> `masked`. | Warns on ClipSpace outlines (`_OutlineCalculationMode=1`), extra MatCaps (`_Matcap2..4`), Fur, AudioLink. |
| **Mochie Uber & Standard** | `mochie` | Uber cel Math/Ramp/Flat/PBR (`_Glossiness` vs `_UseSmoothMap=1`), `_OutlineThicc * _OutlineMult`, Rim, MatCap, Emission; Mochie Standard PBR (auto-swaps `_PackedMap` `R<->B` with `--pack-textures-dir`); Cutout & `_Cull=0` -> `masked`. | Warns on Specular workflow, Refraction, AudioLink (and manual `_PackedMap` swap if `--pack-textures-dir` is omitted). |
| **Unity Standard & URP Lit** | `standard` | Native `ShadingMode=6` (`PBRMix=1.0`) Deferred PBR (`_MainTex`/`_BaseMap`, `_Metallic`, `_Glossiness`/`_Smoothness`, `_BumpMap`, `_EmissionMap`; auto-packs `_MetallicGlossMap` & Albedo-Alpha smoothness `_SmoothnessTextureChannel=1` with `--pack-textures-dir`); Cutout & `_Cull=0` -> `masked`; Transparent -> `visor`. | Warns on Specular workflow (and manual MRO/Normal steps if auto-pack flags are omitted). |
| **XSToon 3.0 & Arktoon** | `auto` | Automatic detection + core shadow, Rim, MatCap, cm outlines, Cutout & Two-Sided -> `masked`. | Lightweight auto-detection; warns on ShadeMap or custom modules. |

---

## 2. Four Zero-Static-Switch Masters & UE 5.0–5.9 Backend Matrix

All 4 Master Materials (`ue5/build_materials.py`) use **0 static switches**, `VT=False`, built-in `/Engine/` default textures, and `EyeAdaptationInverse` exposure compensation (destination pin `""`). They support both **Legacy** (`MSM_DefaultLit` / `MSM_Unlit`) and native **UE 5.7–5.9 Substrate** (`MP_FRONT_MATERIAL` via `SubstrateSlabBSDF` / `SubstrateUnlitBSDF`) graphs automatically:

| Master Material | Legacy Model / Blend | Substrate BSDF (`MP_FRONT_MATERIAL`) | TwoSided | UE 5.4.4 Cooked SM5 `.uexp` | UE 5.9.0 PS Insns (Legacy / Substrate) | Role |
|---|---|---|---|---|---|---|
| **`M_CrossShade_Surface`** | `MSM_DefaultLit` / `BLEND_Opaque` | `SubstrateMetalnessToDiffuseAlbedoF0` -> `SubstrateSlabBSDF` + `MP_AMBIENT_OCCLUSION` | `False` | **77.1 KB** (`77,068` B) | `569` / `594` | Branchless 7-mode shading (`0` TextureRamp, `1` Multilayer Math + 2nd & 3rd bands + RGB border lift, `2` Wrapped, `3` Skin subsurface wrap, `5` Flat, `6` Realistic Deferred PBR, `7` Cloth velvet sheen), safe `UseMRO=0` fallback, Rim & Antipodean Rim, MatCap, Emission. |
| **`M_CrossShade_Masked`** | `MSM_DefaultLit` / `BLEND_Masked` | `SubstrateMetalnessToDiffuseAlbedoF0` -> `SubstrateSlabBSDF` + `MP_AMBIENT_OCCLUSION` + `MP_OPACITY_MASK` | `True` | **129.0 KB** (`128,983` B) | `579` / `603` | Reuses all 7 surface curves with per-instance `AlphaCutoff` (`(Bc.A - AlphaCutoff) + 0.5 -> MP_OPACITY_MASK`; `0.0` = two-sided opaque cloth, `0.4-0.5` = cutout lashes/hair) and `MaterialExpressionTwoSidedSign` backface lighting. |
| **`M_CrossShade_Visor`** | `MSM_Unlit` / `BLEND_Translucent` | Premultiplied `EmissiveColor` + `TransmittanceColor` -> `SubstrateUnlitBSDF` | `False` | **22.9 KB** (`22,939` B) | `169` / `114` | Upright UE5 left-handed Z-up spherical MatCap (`V`-flipped, pole NaN guard) + Fresnel rim translucent glass/visors. |
| **`M_CrossShade_Outline`** | `MSM_Unlit` / `BLEND_Opaque` | `EmissiveColor` -> `SubstrateUnlitBSDF` | `False` | **17.1 KB** (`17,067` B) | `86` / `22` | Solid, base-color-tinted (`OutlineTintMix`), and emissive (`OutlineEmission`) inverted-hull ink + optional GUI WPO snippet (`OPTIONAL_OUTLINE_WPO`). |

- **Combined UE 5.4.4 `PCD3D_SM5` inline footprint:** **~246.1 KB (`246,057` bytes)** across all 4 Masters; every `MI_*` cooks to `0.6–3.9 KB` with `0` embedded shaders and `0` `ShaderArchive` dependencies.

### Unreal Engine 5.0–5.9 Compatibility & `"material_backend"` Option

Top-level preset JSON option `"material_backend"` (and CLI override `--material-backend {auto,legacy,substrate}`, default `"auto"`) controls root graph generation in `ue5/build_materials.py`:

- `"auto"` *(default)*: Queries `r.Substrate` at runtime via `unreal.SystemLibrary.get_console_variable_int_value("r.Substrate")`. Builds native `MP_FRONT_MATERIAL` **Substrate** graphs when `r.Substrate != 0`, and **Legacy** `MSM_DefaultLit` / `MSM_Unlit` graphs when `r.Substrate == 0`.
- `"legacy"`: Forces `MSM_DefaultLit` / `MSM_Unlit` root pins. Raises an actionable `RuntimeError` if `r.Substrate=1` is enabled in the project.
- `"substrate"`: Forces native UE 5.7+ `SubstrateSlabBSDF` / `SubstrateUnlitBSDF` -> `MP_FRONT_MATERIAL` graphs. Raises an actionable `RuntimeError` if the engine lacks Substrate BSDF nodes or if `r.Substrate=0` is active in the project.

| Unreal Engine Version | Verified / Supported Status | Backend & Compatibility Notes |
|---|---|---|
| **UE 5.7 – 5.9** | **Live-verified on UE 5.9.0** (`5.9.0-61469031`, Python 3.13.17) | Both **Native Substrate** (`r.Substrate=1`, `0` errors/warnings/FXC-DXC diagnostics, `0` static switches, live cook exit `0`) **and** **Legacy** (`r.Substrate=0`, default in UE 5.9 Blank/Game templates, `0` errors/warnings/static switches) verified across all 4 Masters + 7 MIs. Omit `-nullrhi` when running headless builds so `recompile_material()` has an active shader RHI. |
| **UE 5.5 – 5.6** | **Supported (Legacy parity)** | Uses identical `MSM_DefaultLit` / `MSM_Unlit` Python APIs, `MaterialExpressionSkyAtmosphereLightIlluminanceOnGround`, and `EyeAdaptationInverse` (`""` pin) verified on UE 5.4.4 and UE 5.9.0. |
| **UE 5.4** | **Live-verified on UE 5.4.4** | Full Legacy `MSM_DefaultLit` / `MSM_Unlit` + verified `PCD3D_SM5`-only inline cook (`246,057` B total, `audit_cooked_sm5.py` = `PASS`, `0` SM6, `0` `ShaderArchive` files). |
| **UE 5.0 – 5.3** | **Supported (Backward-compat fallback)** | `_make_sky_light_illuminance()` automatically falls back from `SkyAtmosphereLightIlluminanceOnGround` (UE 5.4+) to `MaterialExpressionSkyAtmosphereLightIlluminance` (`light_index=0`, UE 5.0–5.3) or white `Constant3Vector(1,1,1,1)`. `ue5/build_materials.py` is AST-verified free of Python 3.10+ runtime syntax so it runs cleanly on UE 5.1–5.3's bundled Python 3.9. |

---

## 3. UE5 Rendering Feature Matrix

| Feature / Mode | Status | Notes |
|---|---|---|
| **TextureRamp (`ShadingMode=0`)** | **Supported** | 1D/2D `RampTex` + `RampOffset` + optional shadow-end RGB tint. |
| **Multilayer Math (`ShadingMode=1`)** | **Supported** | Full RGB `ShadowColor` & `ShadowBorderColor`, 1st, 2nd & 3rd shadow bands, unconditional `fwidth()` AA, pre-step AO. |
| **Wrapped (`ShadingMode=2`)** | **Supported** | Smooth wrapped diffuse (`WrappedWrap`, `WrappedGradStart`, `WrappedGradEnd`, RGB `ShadowColor`). |
| **Skin (`ShadingMode=3`)** | **Supported** | RGB subsurface terminator wrap (`R > G > B` warm scatter across the shadow terminator). |
| **Flat (`ShadingMode=5`)** | **Supported** | Uniform flat lighting + optional subtle PBR integration (`PBRMix`). |
| **Realistic (`ShadingMode=6`)** | **Supported (Native UE5 PBR)** | Forces `EffPBR = 1.0` (only for `ShadingMode` in `[5.5, 6.5)`), routing 100% into UE5 Deferred PBR (`MSM_DefaultLit` or `SubstrateSlabBSDF`) + optional Rim, MatCap, Emission. |
| **Cloth (`ShadingMode=7`)** | **Supported** | Wrapped diffuse + grazing inverse-Fresnel velvet sheen modulated by light visibility & AO. |
| **Cutout & Two-Sided (`M_CrossShade_Masked`)** | **Supported** | `BLEND_Masked` + `TwoSided=True`, per-instance `AlphaCutoff` (`0.0` = two-sided opaque), `TwoSidedSign` backface normal flip, `0` static switches. |
| **Upright Spherical MatCap** | **Supported (Opaque, Masked & Translucent)** | Left-handed Z-up basis (`cross(V, Up)`) with top-down `V`-flip and zenith/nadir pole NaN guard. |
| **Rim, Antipodean Rim & Outlines** | **Supported** | Fresnel/stepped rim (`RimLightMask`), shadow-side Antipodean rim (`AntiRimStrength`), and single or per-slot (`--per-slot-outlines`) pre-extruded Blender hulls with native Shape Key delta transfer (`preserve_shape_keys: true`). |
| **AudioLink / VRChat OSC / GrabPass / Geo Fur** | **Out of Scope** | No AudioLink/OSC runtime or geometry-shader fur in standard UE5 materials; extractor emits clear warnings if detected. |

---

## 4. Material Parameter Reference

### `M_CrossShade_Surface` & `M_CrossShade_Masked`

| Parameter | Type | Default | Purpose |
|---|---|---|---|
| `Bc` / `MRO` / `N` / `E` | Texture2D | Built-in `/Engine/` | Base Color (sRGB; `Bc.A` drives cutout on `Masked`), Linear `R=Metal/G=Rough/B=AO`, DirectX Normal, Emissive |
| `RampTex` / `MatCap` | Texture2D | White / Black | Optional 1D/2D toon ramp (`ShadingMode=0`) and upright spherical MatCap (`clamp` recommended) |
| `AlphaCutoff` *(Masked only)* | Scalar | `0.5` | Per-instance alpha clip threshold (`0.0` = two-sided opaque with zero clipping) |
| `ShadingMode` | Scalar | `1.0` | `0`=TextureRamp, `1`=MultilayerMath, `2`=Wrapped, `3`=Skin, `5`=Flat, `6`=Realistic PBR, `7`=Cloth |
| `PBRMix` / `MetallicPBRBoost` | Scalar | `0.10` / `0.0` | Deferred PBR blend (`ShadingMode=6` forces `EffPBR=1.0`) |
| `UseMRO` / `MetallicValue` / `RoughnessValue` | Scalar | `0.0` / `0.0` / `0.5` | Safe scalar PBR defaults when `UseMRO = 0.0`; samples `MRO` when `1.0` |
| `MetallicScale` / `RoughnessScale` | Scalar | `1.0` / `1.0` | Channel multipliers when `UseMRO = 1.0` |
| `TintColor` | Vector (RGBA) | `(1, 1, 1, 1)` | Linear albedo tint multiplier applied to both PBR and stylized paths |
| `ShadowBorder` / `ShadowBlur` / `ShadowStrength` | Scalar | `0.279` / `0.359` / `1.0` | Primary Half-Lambert cel step center, feather width, and shadow opacity |
| `ShadowColor` / `ShadowBorderColor` | Vector (RGBA) | `(0.623)` / `(0.672)` | Linear RGB shadow floor and midpoint terminator lift color (also drives Skin/Cloth accent) |
| `Shadow2ndBorder` / `Shadow2ndBlur` / `Shadow2ndStrength` / `Shadow2ndColor` | Scalar / Vector | `0.0` / `0.1` / `0.0` | Optional 2nd deep anime shadow band |
| `Shadow3rdBorder` / `Shadow3rdBlur` / `Shadow3rdStrength` / `Shadow3rdColor` | Scalar / Vector | `0.0` / `0.1` / `0.0` | Optional 3rd deepest shadow band (e.g. lilToon `_Shadow3rdColor`) |
| `UsePreStepAO` / `AOShiftMin` / `AOShiftMax` | Scalar | `1.0` / `0.3` / `1.0` | Pre-step AO remap multiplied into `lightMap` before cel stepping |
| `RampOffset` | Scalar | `0.0` | Horizontal UV bias for `ShadingMode = 0` (`TextureRamp`) |
| `WrappedWrap` / `WrappedGradStart` / `WrappedGradEnd` | Scalar | `0.5` / `0.0` / `0.5` | Wrap factor and smoothstep window for Modes `2` (Wrapped), `3` (Skin), and `7` (Cloth) |
| `RimColor` / `RimStrength` / `RimWidth` / `RimSharpness` / `RimLightMask` | Vector / Scalar | White / `0.0` / `0.5` / `0.25` / `0.0` | Soft Fresnel or hard anime rim lighting |
| `AntiRimColor` / `AntiRimStrength` | Vector / Scalar | White / `0.0` | Optional UTS Antipodean shadow-side rim lighting (`1 - rimLit`) |
| `MatCapColor` / `MatCapAdd` / `MatCapMultiply` / `MatCapReplace` | Vector / Scalar | White / `0.0` | Opaque/masked upright spherical MatCap blending |
| `NormalStrength` | Scalar | `1.0` | Tangent-normal intensity (`0` = flat geometric normal) |
| `EmissionColor` / `EmissionStrength` | Vector / Scalar | White / `0.0` | Self-emission tint and intensity |
| `LightColorTintStrength` / `OverallBrightness` | Scalar | `0.22` / `1.05` | Peak-normalized sun hue blend and overall stylized brightness |
| `FallbackLightDir` | Vector (RGBA) | `(-0.30, 0.72, 0.62, 0)` | Character-local key light direction when no atmosphere sun is active |

### `M_CrossShade_Visor` & `M_CrossShade_Outline`

- **`M_CrossShade_Visor`:** `Bc`, `MatCap`, `OpacityVal` (`0.7451`), `MatCapAddToLight` (`0.65`), `FresnelRimStrength` (`0.28`), `OverallBrightness` (`1.0`), `TintColor`, `FresnelColor`.
- **`M_CrossShade_Outline`:** `Bc`, `OutlineColor` (`0,0,0,1`), `OutlineTintMix` (`0.0`), `OutlineTintDarken` (`0.35`), `OutlineEmission` (`0.0`).

---

## 5. Repository Layout

```text
CrossShade-UE5/
├── .github/
│   ├── ISSUE_TEMPLATE/                    # Bug report & feature request forms (EN / JA OK)
│   ├── PULL_REQUEST_TEMPLATE.md           # PR checklist (tests, HLSL sync, 0 switches, clean-room)
│   └── workflows/ci.yml                   # Least-privilege Python 3.10-3.13 CI (Linux & Windows)
├── AGENTS.md                              # Cross-agent repo rules, HLSL sync & validation guide
├── CHANGELOG.md                           # Keep a Changelog release history
├── CONTRIBUTING.md                        # Dev setup, HLSL sync rules, clean-room policy & shader guide
├── LICENSE                                # MIT License
├── README.md / README.ja.md               # Human-friendly English & Japanese front pages
├── SECURITY.md                            # Private vulnerability reporting & security design notes
├── llms.txt                               # Concise LLM context summary & CLI index
├── pyproject.toml                         # PEP 621 packaging & crossshade-* CLI entrypoints
├── docs/
│   ├── images/                            # ue5-character-demo.png, showcase.png, social-preview.png
│   ├── reference.md                       # Full technical & agent reference (this file)
│   ├── vrchat-booth-guide.md (.ja.md)     # VRChat & BOOTH porting cookbook (EN & JA)
│   ├── architecture.md                    # Rendering math, Deferred PBR split, Z-up MatCap & hulls
│   ├── sm5-inline-cooking.md              # Verified UE 5.4.4 PCD3D_SM5-only inline cooking guide
│   └── troubleshooting.md                 # Symptom -> root cause -> fix index
├── schemas/
│   ├── preset.schema.json                 # Draft 2020-12 JSON Schema for UE 5.0-5.9 presets (incl. material_backend)
│   └── outline_config.schema.json         # Draft 2020-12 JSON Schema for Blender outline configs
├── skills/crossshade-ue5/SKILL.md         # Portable AI agent skill for Unity/VRChat -> UE 5.0-5.9 porting
├── ue5/
│   ├── hlsl/                              # Canonical Custom HLSL (surface, visor_matcap, outline)
│   ├── build_materials.py                 # UE 5.0-5.9 Editor Python 4-master builder (Legacy & Substrate) + --dry-run
│   └── examples/                          # Validated presets, vrchat_booth/ templates & 7 MIT .mat fixtures
├── blender/
│   └── build_inverted_hull_outline.py     # Watertight Blender 4.x/5.2.3 LTS inverted-hull outline CLI
├── tools/
│   ├── extract_unity_mat_preset.py        # Stdlib multi-shader .mat -> JSON converter (crossshade-extract)
│   ├── pack_mro.py                        # Stdlib bounded PNG MRO packer & normal flipper (crossshade-pack-mro)
│   └── audit_cooked_sm5.py                # Stdlib UE 5.4 PCD3D_SM5 inline cook auditor (crossshade-audit-sm5)
└── tests/                                 # Zero-dependency stdlib unittest suites (Python 3.10-3.13)
```
