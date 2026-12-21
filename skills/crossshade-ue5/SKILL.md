---
name: crossshade-ue5
description: >-
  Clean-room Unreal Engine 5 (5.0-5.9, Legacy and native UE 5.7-5.9 Substrate, plus UE 5.4
  PCD3D_SM5 inline cooking) stylized and hybrid-PBR shader pipeline, multi-shader
  Unity/VRChat/BOOTH .mat converter (Poiyomi Toon 9.3/10.x, lilToon, UTS2/UTS3, Silent's Cel
  Shading SCSS, Mochie Uber/Standard, Unity Standard/URP Lit; handles Japanese UTF-8 material
  names safely), linear MRO channel packer and OpenGL-to-DirectX normal flipper, watertight
  Blender 4.x/5.x inverted-hull outline builder, and SM5 inline cook auditor. Use when porting
  Unity, VRChat, or BOOTH avatars (セルルック / トゥーンシェーダー / lilToon / 背面法アウトライン), building
  zero-static-switch UE5 toon/masked/visor/outline materials, packing MRO textures, or auditing
  PCD3D_SM5 cooks.
---

# CrossShade-UE5 Agent Playbook

Use this workflow to port Unity or VRChat character materials (Poiyomi 9.3/10.x, lilToon 1.x/2.x, UTS2/UTS3, Silent's Cel Shading SCSS, Mochie Uber/Standard, Unity Standard/URP Lit, XSToon, Arktoon) into self-contained **Unreal Engine 5 (`5.0–5.9`, Legacy & Substrate, incl. UE 5.4 `PCD3D_SM5`)** shaders and watertight **Blender 4.x / 5.2.3 LTS** inverted-hull outlines.

Run commands from the `CrossShade-UE5` repository root (or use installed `crossshade-extract`, `crossshade-pack-mro`, `crossshade-audit-sm5` entrypoints after `pip install`).

## 1. Extract UE5 & Blender Presets from Unity `.mat` Files

```bash
python tools/extract_unity_mat_preset.py \
  path/to/materials/*.mat \
  --shader auto \
  --unity-project path/to/UnityProject \
  --pack-textures-dir packed_mro \
  --per-slot-outlines \
  --material-dir /Game/Characters/Hero/Materials \
  --texture-dir /Game/Characters/Hero/Textures \
  --prefix MI_Hero_ \
  --outline-units cm \
  --output hero_preset.json \
  --outline-output hero_outline_config.json
```

- Pass `--shader {auto,poiyomi,liltoon,uts,scss,mochie,standard}` when a `.mat` lacks `.meta` shader paths or needs explicit override.
- Passing `--unity-project` resolves `.meta` texture GUIDs **and** auto-populates `textures_to_import` (with `"flip_green_channel": true` on normal maps and `"clamp": true` on MatCap/Ramp textures); `--pack-textures-dir` auto-packs linear `MRO` textures (incl. Mochie `_PackedMap` `R↔B` swap and Unity Albedo-Alpha smoothness), and `--per-slot-outlines` generates per-slot outline MIs + Blender `outline_material` overrides.
- Routing performed automatically:
  - Single-sided opaque -> `M_CrossShade_Surface` (`ShadingMode`: `0` TextureRamp, `1` Multilayer Math + 2nd/3rd shadow bands, `2` Wrapped, `3` Skin subsurface wrap, `5` Flat, `6` Realistic PBR, `7` Cloth velvet sheen; plus Rim & UTS Antipodean Rim).
  - Alpha-clipped Cutout (`_Mode=1`, lilToon `_TransparentMode=1`/`lts_cutout*`, UTS `_ClippingMode`, Mochie `_BlendMode=1`, URP `_AlphaClip`) -> `M_CrossShade_Masked` with `AlphaCutoff`.
  - Two-sided opaque (`_Cull == 0` / UTS `_CullMode == 0`) -> `M_CrossShade_Masked` with `AlphaCutoff = 0.0`.
  - Translucent glass/visor -> `M_CrossShade_Visor` (upright Z-up spherical MatCap + Fresnel).
- Inspect `conversion_warnings` in `hero_preset.json` for any remaining out-of-scope modules (AudioLink, GrabPass, geometry fur) or manual steps if `--unity-project`/`--pack-textures-dir` were omitted.

## 2. Pack Linear `MRO` Maps & Flip Unity OpenGL Normals

When a material references separate Metallic, Smoothness/Roughness, or AO textures (or packed Unity/Mochie maps), pack them into linear 8-bit RGB (`R=Metallic, G=Roughness, B=AO`) and set `UseMRO = 1.0` on that MI:

```bash
# Separate Metallic + Smoothness + AO maps
python tools/pack_mro.py --metallic Metallic.png --smoothness Smoothness.png --ao AO.png --output T_Hero_MRO.png

# Unity Standard / lilToon _MetallicGlossMap (R=Metal, A=Smoothness) + _OcclusionMap (G=AO)
python tools/pack_mro.py --metallic MetallicGloss.png --metallic-channel r --smoothness MetallicGloss.png --smoothness-channel a --ao Occlusion.png --ao-channel g --output T_Char_MRO.png

# Mochie Standard _PackedMap (R=AO, G=Roughness, B=Metallic -> swap R<->B)
python tools/pack_mro.py --metallic PackedMap.png --metallic-channel b --roughness PackedMap.png --roughness-channel g --ao PackedMap.png --ao-channel r --output T_Cyber_MRO.png

# Poiyomi _ShadowBorderMask AO-only
python tools/pack_mro.py --metallic-default 0.0 --roughness-default 0.6 --ao ShadowBorderMask.png --ao-channel r --output T_Body_MRO.png
```

For Unity OpenGL (`+Y`) normal maps targeting UE5 DirectX (`-Y`), either pre-flip offline:

```bash
python tools/pack_mro.py --flip-normal-y Normal_GL.png --normal-output T_Hero_N.png
```

or leave the PNG untouched and set `"flip_green_channel": true` on its entry in `textures_to_import` inside `hero_preset.json`.

## 3. Validate Preset Offline Before Launching Unreal Engine

Always dry-run validate against the schema (`schemas/preset.schema.json`) and 7 synced HLSL blocks first:

```bash
python ue5/build_materials.py --config hero_preset.json --dry-run
```

## 4. Build Watertight Inverted-Hull Outlines in Blender (Optional)

```bash
blender --background --python blender/build_inverted_hull_outline.py -- \
  --input path/to/character.blend \
  --output path/to/character_outlined.fbx \
  --config hero_outline_config.json \
  --outline-material-name MI_Hero_Outline \
  --width-unit cm \
  --fbx-scale 0.01
```

- Use `--width-unit cm --fbx-scale 0.01` for UE5 cm-scale rigs (~170–200 Blender units tall) or `--width-unit m --fbx-scale 1.0` for standard Blender meter-scale rigs (~1.7–2.0 units tall).
- Shape Keys / Morph Targets (ARKit / VRChat `vrc.v_*` visemes) are preserved natively by default (`"preserve_shape_keys": true`) and their morph deltas are transferred onto the extruded outline shell; remind users to enable **Import Morph Targets** on UE5 FBX import.

## 5. Build Master Materials & Material Instances in Unreal Engine 5 (`5.0–5.9`)

Headless commandlet (omit `-nullrhi` so `recompile_material()` has an active shader RHI):

```bash
UnrealEditor-Cmd.exe path/to/MyProject.uproject \
  -ExecutePythonScript="ue5/build_materials.py --config hero_preset.json" \
  -stdout -utf8output -unattended -nop4
```

Or inside Unreal Editor GUI (**Python Editor Script Plugin** enabled -> `Window -> Output Log` -> `Python`):

```python
import os, sys; os.environ["CROSSSHADE_CONFIG"] = "path/to/hero_preset.json"; sys.argv = ["build_materials.py"]
exec(open("path/to/CrossShade-UE5/ue5/build_materials.py", encoding="utf-8").read(), {"__file__": "path/to/CrossShade-UE5/ue5/build_materials.py", "__name__": "__main__"})
```

- **Backend auto-detection (`"material_backend": "auto" | "legacy" | "substrate"`, or CLI `--material-backend`):** Defaults to `"auto"`, querying `r.Substrate` at runtime to build native **UE 5.7–5.9 Substrate** (`SubstrateSlabBSDF` / premultiplied `SubstrateUnlitBSDF` -> `MP_FRONT_MATERIAL`, live-verified on UE 5.9.0) when `r.Substrate=1`, or **Legacy** (`MSM_DefaultLit` / `MSM_Unlit`, live-verified on UE 5.4.4 & UE 5.9.0, with automatic `SkyAtmosphereLightIlluminance` + Python 3.9 fallback for UE 5.0–5.3) when `r.Substrate=0`.
- Re-running `build_materials.py` updates existing Masters in-place without breaking Material Instance references.
- For standard UE5 DX12/SM6/Virtual-Texture/Substrate projects, set `"require_no_virtual_textures": false` if VT is enabled and skip Step 6.

## 6. Cook & Audit Inline `PCD3D_SM5` Shaders (UE 5.4 SM5 / Add-on Pack Targets)

Configure `DefaultEngine.ini` (`PCD3D_SM5` only, `r.VirtualTextures=False`) and `DefaultGame.ini` (`bShareMaterialShaderCode=False`) per `docs/sm5-inline-cooking.md`, cook Windows unversioned, then run:

```bash
python tools/audit_cooked_sm5.py \
  --materials-dir path/to/Saved/Cooked/Windows/MyProject/Content/Characters/Hero/Materials \
  --cooked-root path/to/Saved/Cooked/Windows/MyProject
```

Expected verified PASS: all 4 Masters embed `PCD3D_SM5` (`0` `PCD3D_SM6`), all `MI_*` embed `0` shaders (`0.6–3.9 KB`), and `0` `ShaderArchive-*.ushaderbytecode` files exist.

## 7. Reference Docs & Troubleshooting

- Technical reference (shader conversion matrix, UE 5.0–5.9 Legacy/Substrate compatibility, parameter tables): `docs/reference.md`
- VRChat & Booth porting cookbook (CC0 test avatars, `ue5/examples/vrchat_booth/` templates, MRO recipes, `m`/`cm` scale cheat sheet, viseme preservation): `docs/vrchat-booth-guide.md`
- Architecture & math: `docs/architecture.md`
- SM5 inline cooking guide: `docs/sm5-inline-cooking.md`
- Common fixes (checkerboard material, Substrate/Legacy mismatches, `-nullrhi`, inverted normals, metallic plastic look, upside-down MatCaps, outline cracks, Python pin errors): `docs/troubleshooting.md`
- Schemas: `schemas/preset.schema.json`, `schemas/outline_config.schema.json`
- Unit tests: `python -m unittest discover -s tests -v`
