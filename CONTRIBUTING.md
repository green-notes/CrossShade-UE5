# Contributing to CrossShade-UE5

Thank you for your interest in contributing to **CrossShade-UE5**! This guide covers our development workflow, shader architecture invariants, clean-room policy, and how to add new Unity/VRChat shader profiles.

---

## Development Setup & Running Tests

CrossShade-UE5's CLI tools and unit test suite use **Python 3.10+ standard library only** — zero third-party packages, and no Unreal Engine or Blender installation is required to run CI tests locally.

Run the full test suite from the repository root:

```bash
python -m unittest discover -s tests -v
```

Before opening a pull request, ensure:
- Every test under `tests/` passes with zero failures or errors.
- All files use LF line endings (enforced by [`.gitattributes`](.gitattributes)).
- No temporary artifacts (`__pycache__/`, `.blend`, `.fbx`, `.uasset`, `.uexp`, `.pak`, `.utoc`, `.ucas`, local logs) are staged.

---

## Core Architecture Invariants

Every pull request touching shaders, material builders, or presets must preserve these invariants:

### 1. HLSL ↔ `FALLBACK_HLSL` 1:1 Sync Rule

`ue5/build_materials.py` loads Custom HLSL node code from `ue5/hlsl/*.hlsl` using explicit block markers (`// BEGIN_CUSTOM_EXPR:<NAME>` … `// END_CUSTOM_EXPR:<NAME>`) and falls back to the embedded `FALLBACK_HLSL` dictionary when run standalone.

All **7** active custom-expression blocks **must stay 1:1 identical** between `ue5/hlsl/*.hlsl` and `FALLBACK_HLSL` in [`ue5/build_materials.py`](ue5/build_materials.py):

| File | Block Names |
|---|---|
| [`ue5/hlsl/crossshade_surface.hlsl`](ue5/hlsl/crossshade_surface.hlsl) | `SURFACE_MRO_PBR`, `SURFACE_LIGHTMAP`, `SURFACE_ALBEDO`, `SURFACE_SHADE` |
| [`ue5/hlsl/crossshade_visor_matcap.hlsl`](ue5/hlsl/crossshade_visor_matcap.hlsl) | `MATCAP_UV`, `VISOR_COMBINE` |
| [`ue5/hlsl/crossshade_outline.hlsl`](ue5/hlsl/crossshade_outline.hlsl) | `OUTLINE_COLOR` *(note: `OPTIONAL_OUTLINE_WPO` is GUI-only and intentionally omitted from `FALLBACK_HLSL`)* |

`tests/test_tools.py` automatically asserts exact string equality between every HLSL file block and `FALLBACK_HLSL` and checks balanced braces/parentheses. Always update both files in the same commit.

### 2. Zero Static Switches, Legacy & Substrate (`UE 5.0–5.9`), and `PCD3D_SM5` Invariants

CrossShade-UE5 targets **Unreal Engine 5 (`5.0–5.9`, Legacy & Native Substrate)** with automatic `"material_backend"` (`"auto" | "legacy" | "substrate"`) routing, while preserving self-contained **UE 5.4 Shader Model 5 (`PCD3D_SM5`)** inline shader cooking (`bShareMaterialShaderCode=False`, Virtual Texturing disabled) and **Python 3.9** runtime syntax compatibility in `ue5/build_materials.py` for UE 5.1–5.3 Editor Python:

- **Zero static switches:** Never introduce `MaterialExpressionStaticSwitchParameter` or `StaticComponentMaskParameter` nodes in any of the 4 Master Materials (`M_CrossShade_Surface`, `M_CrossShade_Masked`, `M_CrossShade_Visor`, `M_CrossShade_Outline`) or Material Instances across either the Legacy (`MSM_DefaultLit` / `MSM_Unlit`) or UE 5.7–5.9 Substrate (`SubstrateSlabBSDF` / premultiplied `SubstrateUnlitBSDF` → `MP_FRONT_MATERIAL`) graph paths. Use branchless dynamic scalar parameters (`ShadingMode`, `AlphaCutoff`, `UseMRO`, `UsePreStepAO`, `RimStrength`, `MatCapAdd`, etc.) and evaluate screen-space derivatives (`fwidth`) unconditionally before mode selection.
- **Zero embedded MI shaders:** Every `MI_*` asset must inherit its parent Master's compiled shader map 100% (`0` embedded shaders, typically `0.6–3.9 KB` `.uexp` on UE 5.4.4 `PCD3D_SM5`).
- **Guaranteed `/Engine/` defaults:** Every `TextureSampleParameter2D` default must reference a built-in `/Engine/` texture (`WhiteSquareTexture`, `Black`, `BaseFlattenLinearColor`, `DefaultNormal`) so Masters have zero external package dependencies.
- **No Virtual Textures:** Keep `virtual_texture_streaming = False` on all textures (`require_no_virtual_textures: true`).
- **`EyeAdaptationInverse` `""` pin rule (`UE 5.0–5.9`):** In UE 5.0–5.9 Editor Python, always wire `MaterialExpressionEyeAdaptationInverse` with destination pin `""` (empty string) — `"LightValue"` silently fails on UE 5.4–5.9 — and verify every `connect_material_expressions` return value. Keep the automatic `SkyAtmosphereLightIlluminanceOnGround` (UE 5.4+) → `SkyAtmosphereLightIlluminance(light_index=0)` (UE 5.0–5.3) fallback intact.
- **Cook & Substrate verification:** Whenever Master Material graphs or HLSL change, verify both UE 5.4 `PCD3D_SM5`-only inline cooking (see [`docs/sm5-inline-cooking.md`](docs/sm5-inline-cooking.md) and audit with `python tools/audit_cooked_sm5.py`) and UE 5.7–5.9 Native Substrate (`r.Substrate=1` → `MP_FRONT_MATERIAL`, `0` static switches, `0` compile errors/warnings).

---

## Clean-Room Policy (Strictly Enforced)

CrossShade-UE5 is an independent, MIT-licensed clean-room toolkit. Contributors **must not** include:

- Proprietary or third-party shader source code (CG/HLSL/ShaderLab code copied from Poiyomi, lilToon, UTS2/UTS3, Silent's Cel Shading, Mochie, Unity Built-in/URP/HDRP shaders, or any commercial/licensed shader package).
- Third-party 3D models, paid or community avatars, textures, or ripped/extracted game assets.
- Encryption keys, local filesystem paths, credentials, or user-specific metadata.

When adding `.mat` extractor support for external shaders, reference **only** publicly visible serialized Unity YAML property names, shader keywords, and standard rendering math (e.g., IEC 61966-2-1 sRGB conversion, Half-Lambert cel stepping, spherical MatCap projection). Any showcase imagery or sample fixtures committed to the repository must be 100% original/synthetic and MIT-compatible.

---

## Adding a New Unity/VRChat Shader Profile

To add support for another Unity or VRChat avatar shader in [`tools/extract_unity_mat_preset.py`](tools/extract_unity_mat_preset.py):

1. **Document serialized YAML properties (clean-room):** Identify the shader's `m_SavedProperties` (`m_TexEnvs`, `m_Ints`, `m_Floats`, `m_Colors`), `m_ValidKeywords`, `stringTagMap`, and outline width units from public documentation or serialized `.mat` headers — never copy shader source code.
2. **Add auto-detection & CLI flag support:**
   - Register the profile identifier in the shader auto-detection heuristic (checking distinctive property names/keywords while avoiding false positives against existing profiles).
   - Expose the profile in `--shader` so users can force it explicitly.
3. **Map parameters to CrossShade-UE5 targets:**
   - Route single-sided opaque surfaces to `M_CrossShade_Surface` (`ShadingMode`: `0` TextureRamp, `1` Multilayer Math, `2` Wrapped, `5` Flat, `6` Realistic PBR), alpha-clipped cutout & two-sided opaque (`_Cull == 0`) surfaces to `M_CrossShade_Masked` (`AlphaCutoff`), and translucent glass/visor materials to `M_CrossShade_Visor`.
   - Convert sRGB colors to linear via `srgb_to_linear` and convert the source shader's outline width units cleanly to centimeters (`outline_units`).
   - Emit actionable warnings when separate Metallic/Roughness/Smoothness/AO maps require `tools/pack_mro.py` (`UseMRO = 1.0`), when OpenGL normal maps need `"flip_green_channel": true` (or `tools/pack_mro.py --flip-normal-y`), or when unsupported modules (e.g., AudioLink, GrabPass, geometry fur shells) are detected.
4. **Add a synthetic `.mat` fixture:** Place a minimal, synthetic, MIT-licensed `.mat` file under `ue5/examples/sample_unity_mats/` exercising the new shader's key parameters.
5. **Write unit tests:** Add tests in `tests/test_extractors.py` covering auto-detection, explicit `--shader` selection, parameter/color/outline mapping, warning messages, and cross-validation against both `ue5/build_materials.py:validate_preset` and `blender/build_inverted_hull_outline.py:validate_config`.
6. **Update documentation:** Add the new shader row to the compatibility table in [`README.md`](README.md) and note the change in [`CHANGELOG.md`](CHANGELOG.md).

---

## Pull Request Process

1. Fork the repository and create a focused feature branch from `main`.
2. Keep pull requests scoped to a single feature, shader profile, or bug fix.
3. Run `python -m unittest discover -s tests -v` and verify all checks pass.
4. Fill out every item in [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md).
