# VRChat & Booth Avatar Porting Cookbook

**English** | [日本語 (vrchat-booth-guide.ja.md)](vrchat-booth-guide.ja.md)

A practical, clean-room guide for porting **VRChat** and **Booth** avatars (Poiyomi 9.3/10.x, lilToon 1.x/2.x, UTS2/UTS3, Silent's Cel Shading SCSS, Mochie Uber/Standard, and Unity Standard/URP Lit) into **Unreal Engine 5 (5.0–5.9)** using **CrossShade-UE5** and **Blender 4.x / 5.2.3 LTS**.

> **Creator-License & Clean-Room Reminder:** CrossShade-UE5 bundles **zero** third-party or CC0 character meshes, character textures, or proprietary shader code (showcase images are renders only) — this repository contains only original MIT-licensed Python scripts, HLSL, JSON templates, and documentation. Any paid or community Booth, Gumroad, Jinxxy, or VRChat avatar meshes and textures you port remain strictly governed by their original creator's license (personal use only unless redistribution is explicitly licensed).

![CrossShade-UE5 Live UE 5.4 Character Showcase](images/ue5-character-demo.png)

*Live Unreal Engine 5.4.4 (`PCD3D_SM5`) renders of three verified **CC0 1.0 Public Domain** open-source characters shaded end-to-end with CrossShade-UE5 (`Sendagaya Shino`, `Cool Tiger`, and `Psichonaut` — renders only, zero character assets bundled).*

---

## 1. Free Open-Source Test Avatars (Links Only)

Want to test the entire CrossShade-UE5 pipeline end-to-end before touching a paid avatar? These external community avatars are free to download directly from their creators (not bundled in this repository):

| Archetype | Shader Focus | Free Open-Source Test Avatar | License & Notes |
|---|---|---|---|
| **Booth Anime** | lilToon 1.x/2.x + cutout lashes + tinted ink | Legacy **VRoid β Sample Models** by pixiv: [Sendagaya Shino](https://hub.vroid.com/characters/6912965120285194650/models/4553255150821595180) ([VRM mirror](https://github.com/madjin/vrm-samples/blob/master/vroid/beta/Sendagaya_Shino.vrm)) / [Sakurada Fumiriya (Standard Uniform Ver.)](https://hub.vroid.com/characters/6912965120285194650/models/2261505926203110716) | **CC0 1.0 Universal** copyright waiver on these legacy VRoid β models only. **Warning:** Newer VRoid Studio `AvatarSample_A–Z` models are governed by VRoid Hub Terms (not CC0), and **do not** use Unity-Chan (UCL license) for redistribution or open-source test fixtures. |
| **VRChat Furry** | Poiyomi 9.3/10.x + welded outlines | **Cool Tiger** (`100Avatars R3` Avatar 283, Polygonal Mind / [Open Source Avatars](https://www.opensourceavatars.com) · [`ToxSam/open-source-avatars`](https://github.com/ToxSam/open-source-avatars)) | **CC0 1.0 Universal** (includes 2K Albedo, Normal, and Unity MaskMap PNGs — ideal for `pack_mro.py` + welded black outlines). *(Alternative for personal non-commercial testing only: [`trev3d/vrcfox`](https://github.com/trev3d/vrcfox) — **`CC BY-NC 4.0`** NonCommercial; respect the creator's SFW-only request.)* |
| **VRChat Cyber / Armor / Mecha** | Mochie / Unity Standard PBR + Visor MatCap | **Psichonaut** (`100Avatars R3` Avatar 210 — metallic suit + translucent glass helmet dome) & other sci-fi models via [Open Source Avatars](https://www.opensourceavatars.com) / [`ToxSam/open-source-avatars`](https://github.com/ToxSam/open-source-avatars) / [`ToxSam/osa-gallery`](https://github.com/ToxSam/osa-gallery) | **CC0 1.0 Universal** VRM library (4,200+ avatars). For non-VRM native PBR reference rigs, see [Blender Studio Characters](https://studio.blender.org/characters/) (CC-BY). |

---

## 2. Ready-to-Use Archetype Templates ([`ue5/examples/vrchat_booth/`](../ue5/examples/vrchat_booth/))

Five validated, zero-asset JSON templates cover the three most common VRChat & Booth character workflows out of the box. Copy the closest template, point `"material_dir"` / `"texture_dir"` to your UE5 folders, bind your textures, and dry-run validate (`python ue5/build_materials.py --config <preset.json> --dry-run`):

### A. Booth Anime (`lilToon` 1.x / 2.x)

- **UE5 preset:** [`preset_booth_anime_liltoon.json`](../ue5/examples/vrchat_booth/preset_booth_anime_liltoon.json) (9 Material Instances across all 4 zero-static-switch Masters):
  - `MI_Booth_Face` (`surface`, `ShadingMode=1.0`, soft warm shadow & peach terminator border lift)
  - `MI_Booth_Body` (`surface`, `ShadingMode=1.0`, 2-band cool RGB shadows + pre-step AO)
  - `MI_Booth_Hair` (`surface`, `ShadingMode=1.0`, 2-band shadow + directional Rim + hair `MatCapAdd`)
  - `MI_Booth_Eyelashes` (`masked`, `AlphaCutoff=0.45`, `ShadingMode=1.0` — clean cutout lashes)
  - `MI_Booth_Eyes` (`surface`, `ShadingMode=1.0`, subtle iris `EmissionStrength=0.25`)
  - `MI_Booth_SkirtTwoSided` (`masked`, `AlphaCutoff=0.0` — two-sided `_Cull=0` opaque cloth with backface normal flip)
  - `MI_Booth_MetalTrim` (`surface`, `ShadingMode=1.0`, `UseMRO=1.0`, `MetallicPBRBoost=0.40`)
  - `MI_Booth_Glasses` (`visor`, upright Z-up spherical MatCap + Fresnel glass highlight)
  - `MI_Booth_Outline` (`outline`, base-color-tinted soft anime ink: `OutlineTintMix=0.75`, `OutlineTintDarken=0.35`, `Bc` bound)
- **Blender outline config:** [`outline_config_booth_anime.json`](../ue5/examples/vrchat_booth/outline_config_booth_anime.json) — meter-scale Booth FBX (`"width_unit": "m"`, `"weld_tolerance": 0.0001`), subtle `0.08–0.12 cm` widths across 5 slots, excludes lashes/eyes/glasses/`EyeHighlight`/`Blush`, and masks English, romanized, and Japanese kanji/kana Booth facial bone prefixes (`Eyelid`, `EyeLid`, `Eyebrow`, `Lip`, `Mouth`, `Teeth`, `Tongue`, `Mabuta`, `Mayu`, `Kuchi`, `Shita`, `まぶた`, `眉`, `目`, `口`, `歯`, `舌`, `唇`).

### B. VRChat Stylized Furry (`Poiyomi` 9.3 / 10.x)

- **UE5 preset:** [`preset_vrchat_furry_poiyomi.json`](../ue5/examples/vrchat_booth/preset_vrchat_furry_poiyomi.json) (7 Material Instances across all 4 Masters):
  - `MI_Furry_BodyFur` (`surface`, `ShadingMode=1.0`, `UseMRO=1.0`, `UsePreStepAO=1.0`, `AOShiftMin=0.35`, cool shadow + warm border)
  - `MI_Furry_FluffMane` (`surface`, `ShadingMode=2.0` Wrapped plush fur + soft grazing Rim)
  - `MI_Furry_Eyes` (`surface`, `ShadingMode=1.0`, iris `EmissionStrength=0.25`)
  - `MI_Furry_LeatherMetal` (`surface`, `ShadingMode=1.0`, `UseMRO=1.0`, `MetallicPBRBoost=0.35`)
  - `MI_Furry_Visor` (`visor`, upright Z-up spherical MatCap dome + Fresnel rim)
  - `MI_Furry_ClothScarf` (`surface`, `ShadingMode=5.0` Flat cloth, `NormalStrength=0.35`)
  - `MI_Furry_Outline` (`outline`, bold black comic ink `OutlineColor: [0, 0, 0, 1]`)
- **Blender outline config:** [`outline_config_vrchat_furry.json`](../ue5/examples/vrchat_booth/outline_config_vrchat_furry.json) — UE5 centimeter-scale rig (`"width_unit": "cm"`, `"weld_tolerance": 0.01`), `0.21 cm` body/fluff/leather and `0.15 cm` scarf, excludes eyes/visor, enables snout/muzzle/eyelid/jaw/mouth/tongue/teeth bone-weight masking and small interior island exclusion.

### C. VRChat Cyber / Armor / Mecha (`Mochie` + `Standard PBR`)

- **UE5 preset:** [`preset_vrchat_cyber_pbr.json`](../ue5/examples/vrchat_booth/preset_vrchat_cyber_pbr.json) (5 Material Instances):
  - `MI_Cyber_ArmorPlate` (`surface`, `ShadingMode=6.0` Realistic Deferred PBR, `PBRMix=1.0`, `UseMRO=1.0`, subtle cyan Rim)
  - `MI_Cyber_ChromeTrim` (`surface`, `ShadingMode=6.0`, `PBRMix=1.0`, `UseMRO=0.0`, `MetallicValue=0.95`, `RoughnessValue=0.15`, `MatCapAdd=0.25`)
  - `MI_Cyber_NeonCircuit` (`surface`, `ShadingMode=6.0`, `PBRMix=1.0`, `EmissionStrength=2.5` exposure-compensated cyan glow)
  - `MI_Cyber_HologramVisor` (`visor`, icy cyan translucent MatCap + strong Fresnel rim)
  - `MI_Cyber_UnderSuit` (`surface`, `ShadingMode=2.0` Wrapped matte fabric, `UseMRO=1.0`, `PBRMix=0.20`)

---

## 3. Copy-Paste `tools/pack_mro.py` Channel-Swap Recipes

CrossShade-UE5 packs Metallic, Roughness, and Ambient Occlusion into a single linear 8-bit RGB **`MRO`** texture (`R = Metallic`, `G = Roughness`, `B = AO`) with `UseMRO = 1.0`. `tools/pack_mro.py` (or installed `crossshade-pack-mro`) supports passing the **same input PNG** across multiple channel flags in pure stdlib Python:

### Unity Standard / lilToon `_MetallicGlossMap` (`R=Metal`, `A=Smoothness`) + `_OcclusionMap` (`G=AO`)

```bash
python tools/pack_mro.py \
  --metallic MetallicGloss.png --metallic-channel r \
  --smoothness MetallicGloss.png --smoothness-channel a \
  --ao Occlusion.png --ao-channel g \
  --output T_Char_MRO.png
```

*(`--smoothness` automatically inverts Unity Smoothness into UE5 Roughness via `1.0 - Smoothness`.)*

### Mochie Standard `_PackedMap` (`R=AO`, `G=Roughness`, `B=Metallic` → swap `R ↔ B`)

```bash
python tools/pack_mro.py \
  --metallic PackedMap.png --metallic-channel b \
  --roughness PackedMap.png --roughness-channel g \
  --ao PackedMap.png --ao-channel r \
  --output T_Cyber_MRO.png
```

### Poiyomi `_ShadowBorderMask` AO-Only (No Metallic/Roughness Maps)

```bash
python tools/pack_mro.py \
  --metallic-default 0.0 \
  --roughness-default 0.6 \
  --ao ShadowBorderMask.png --ao-channel r \
  --output T_Body_MRO.png
```

### Unity OpenGL (`+Y`) → UE5 DirectX (`-Y`) Normal Map Flip

Choose **one** method (do not apply both, or the green channel will flip twice):

- **Offline PNG conversion:**
  ```bash
  python tools/pack_mro.py \
    --flip-normal-y Normal_GL.png \
    --normal-output T_Char_N.png
  ```
- **Non-destructive UE5 import flag:** Keep the source PNG untouched and set `"flip_green_channel": true` on the texture entry in `"textures_to_import"` inside your preset JSON so [`ue5/build_materials.py`](../ue5/build_materials.py) enables Unreal's native **Flip Green Channel** property at import time.

---

## 4. Finding `.mat` Files (VCC Projects, `.unitypackage`, Locked vs. Unlocked)

- **VRChat Creator Companion (VCC) Unity Projects:** Materials live under `Assets/<AvatarFolder>/Materials/*.mat`. Pass `--unity-project path/to/VCCProject` to [`tools/extract_unity_mat_preset.py`](../tools/extract_unity_mat_preset.py) to resolve `.meta` texture GUIDs **and** auto-populate `textures_to_import` (with `"flip_green_channel": true` on normal maps and `"clamp": true` on MatCaps/ramps). Add `--pack-textures-dir` to auto-pack linear `MRO` textures (including Mochie `_PackedMap` `R↔B` swap and Unity Albedo-Alpha smoothness), and `--per-slot-outlines` if your avatar uses distinct ink colors per slot:
  ```bash
  python tools/extract_unity_mat_preset.py \
    "path/to/VCCProject/Assets/MyAvatar/Materials/*.mat" \
    --shader auto \
    --unity-project "path/to/VCCProject" \
    --pack-textures-dir packed_mro \
    --per-slot-outlines \
    --material-dir /Game/Characters/MyAvatar/Materials \
    --texture-dir /Game/Characters/MyAvatar/Textures \
    --prefix MI_MyAvatar_ \
    --output my_avatar_preset.json \
    --outline-output my_avatar_outline.json
  ```
- **Extracting a `.unitypackage` without launching Unity:** A `.unitypackage` is a standard gzip-compressed tar archive (`tar -xzf Avatar.unitypackage -C extracted/`). Each GUID subfolder holds `pathname` (relative `Assets/...` path), `asset` (the actual `.mat`, `.png`, or `.fbx` bytes), and `asset.meta` (the Unity GUID metadata). Restoring each `asset` and `asset.meta` to the path listed in `pathname` gives you a complete directory tree that `--unity-project` can read directly.
- **Locked vs. Unlocked Poiyomi & lilToon `.mat` files:** Both **unlocked** materials and **locked / optimized** Poiyomi materials (`Hidden/Locked/Poiyomi/...` under `OptimizedShaders/`) preserve the exact same serialized `m_SavedProperties` (`_MainTex`, `_ShadowColor`, `_LineWidth`, `_Cutoff`, `_RimColor`, etc.). `--shader auto` identifies them via property/keyword fingerprints even when a locked shader GUID is project-local — and you can always pass `--shader poiyomi` or `--shader liltoon` explicitly if needed.

---

## 5. Scene Scale Cheat Sheet (`m` vs. `cm`)

Blender outline configs store per-slot widths canonically in **centimeters** (`"slots": { "Body": { "width": 0.12 } }` = `1.2 mm`), and `build_inverted_hull_outline.py` scales them by `"width_unit"` (`1.0` for `cm`, `0.01` for `m`). Match your flags to your Blender scene height so outlines never balloon 100× or vanish:

| Blender Rig Scene Scale | Typical Character Height in Blender | `extract_unity_mat_preset.py` | `outline_config.json` (`width_unit` / `weld_tolerance`) | Blender CLI (`--width-unit` / `--fbx-scale`) |
|---|---|---|---|---|
| **Booth / VRChat Meter-Scale FBX** | `1.5 – 1.8` units (`m`) | `--outline-units m` | `"width_unit": "m"`, `"weld_tolerance": 0.0001` | `--width-unit m --fbx-scale 1.0` |
| **UE5 Centimeter-Scale Rig** | `150 – 180` units (`cm`) | `--outline-units cm` | `"width_unit": "cm"`, `"weld_tolerance": 0.01` | `--width-unit cm --fbx-scale 0.01` |

*(If your Blender outline looks 100× too thick or invisible, check this table first — see [`docs/troubleshooting.md`](troubleshooting.md).)*

---

## 6. Preserving VRChat Visemes (`vrc.v_*`) & ARKit BlendShapes

[`blender/build_inverted_hull_outline.py`](../blender/build_inverted_hull_outline.py) **natively preserves all Blender Shape Keys / Morph Targets by default** (`"preserve_shape_keys": true`) — including VRChat `vrc.v_aa`..`vrc.v_ou` lip-sync visemes, eye blinks, and ARKit 52 facial blendshapes (verified end-to-end in Blender 5.2.3 LTS with FBX 7400 round-trip):

- **Exact Base Preservation:** Every original Shape Key (vertex coordinates, key order, `relative_key` links, `value`, `slider_min`/`slider_max`, `mute`, `vertex_group` mask, and `use_relative`) is restored byte-for-byte on the base mesh vertices.
- **Watertight Outline Delta Transfer:** Each extruded outline vertex receives `orig_key[src_vi] + rest_extrusion_offset`, so relative morph deltas (`key - ref_key`) match the base surface identically and welded UV seams stay watertight across any blendshape weight.

**Checklist for clean morph-driven faces in UE5:**

1. Keep `"preserve_shape_keys": true` (default) in `outline_config.json` and run `build_inverted_hull_outline.py` directly on your morph-driven `Face` / `Body` meshes.
2. Mask delicate facial crevices with `mask_bone_prefixes` (eyelids, lips, mouth, jaw — English, romanized, and Japanese kanji/kana prefixes are pre-populated in [`outline_config_booth_anime.json`](../ue5/examples/vrchat_booth/outline_config_booth_anime.json)) and add eyes/lashes/teeth/tongue to `exclude_slots` so expressive morphs stay crisp.
3. In Unreal Engine 5's **FBX Import Options** dialog, make sure **Import Morph Targets** is checked (CrossShade exports with `use_mesh_modifiers=False` so Blender preserves all Shape Keys in the `.fbx`).
4. Set `"preserve_shape_keys": false` only if you explicitly want to strip morph targets (for example, on a static prop or a separate outline-only proxy).

---

## 7. Soft Tinted Anime Ink vs. Bold Black Comic Ink

`M_CrossShade_Outline` supports both pastel Booth anime ink and high-contrast comic/furry ink with zero static switches via `OutlineTintMix`, `OutlineTintDarken`, `OutlineColor`, and `OutlineEmission`:

| Visual Style | Reference Template | `OutlineTintMix` | `OutlineTintDarken` | `OutlineColor` | Typical Slot Width (`cm`) |
|---|---|---|---|---|---|
| **Soft Tinted Booth Anime Ink** | [`preset_booth_anime_liltoon.json`](../ue5/examples/vrchat_booth/preset_booth_anime_liltoon.json) | `0.75` (`Bc` bound) | `0.35` | Dark plum/slate fallback `[0.06, 0.04, 0.08, 1.0]` | `0.08 – 0.12` |
| **Bold Black Comic / Furry Ink** | [`preset_vrchat_furry_poiyomi.json`](../ue5/examples/vrchat_booth/preset_vrchat_furry_poiyomi.json) | `0.0` | `0.35` *(default, unused)* | Solid black `[0.0, 0.0, 0.0, 1.0]` | `0.15 – 0.21` |
| **Glowing Cyber / Neon Rim Hull** | Custom `MI_*_Outline` | `0.0` (or `0.5`) | `0.5` | Accent hue + `OutlineEmission = 1.5..3.0` | `0.10 – 0.18` |

---

## Next Steps

- Build your preset in Unreal Engine 5 (5.0–5.9, Legacy or Substrate) via GUI or CLI: [`README.md`](../README.md)
- Cook self-contained `PCD3D_SM5` inline shaders & audit with `crossshade-audit-sm5`: [`docs/sm5-inline-cooking.md`](sm5-inline-cooking.md)
- Fix checkerboard SM5 materials, Substrate/Legacy mismatches, inverted normals, or outline seams: [`docs/troubleshooting.md`](troubleshooting.md)
