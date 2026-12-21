# CrossShade-UE5

[![CI](https://github.com/green-notes/CrossShade-UE5/actions/workflows/ci.yml/badge.svg)](https://github.com/green-notes/CrossShade-UE5/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Unreal Engine 5.0–5.9](https://img.shields.io/badge/Unreal%20Engine-5.0%E2%80%935.9-0E1128.svg)](docs/reference.md)

**English** | [日本語 (README.ja.md)](README.ja.md) · [Quickstart](#quickstart) · [VRChat & BOOTH Guide](docs/vrchat-booth-guide.md) · [Technical Reference](docs/reference.md) · [Troubleshooting](docs/troubleshooting.md)

Bring stylized characters from Unity, VRChat, and BOOTH into **Unreal Engine 5 (5.0–5.9)** without rebuilding every material by hand.

CrossShade-UE5 reads your Unity `.mat` files, packs PBR textures, flips OpenGL normals, extrudes seam-free outlines in Blender (keeping facial shape keys intact), and builds lightweight UE5 materials for both standard Legacy and Substrate projects — with no engine source edits, no external Python dependencies, and no shader permutation bloat.

![CrossShade-UE5 Live UE 5.4 Character Showcase](docs/images/ue5-character-demo.png)

*Live, unedited Unreal Engine 5.4 captures built directly with CrossShade-UE5 (no character models or textures are bundled in this repo):*
- **Left — [Sendagaya Shino](https://hub.vroid.com/characters/6912965120285194650/models/4553255150821595180)** ([CC0 1.0 VRM mirror](https://github.com/madjin/vrm-samples/blob/master/vroid/beta/Sendagaya_Shino.vrm), legacy VRoid β sample by pixiv Inc.) — BOOTH anime look with cutout eyelashes, two-sided clothes, and base-tinted outlines.
- **Center — Cool Tiger** (`100Avatars R3` #283, Polygonal Mind / [Open Source Avatars](https://www.opensourceavatars.com), CC0 1.0) — Poiyomi-style 2-band cel shading, rim light, and crisp black ink outlines.
- **Right — Psichonaut** (`100Avatars R3` #210, Polygonal Mind / [Open Source Avatars](https://www.opensourceavatars.com), CC0 1.0) — Metallic PBR armor paired with a reflective translucent MatCap glass visor.

---

## What It Does

- **Converts Unity & VRChat `.mat` files** — Auto-detects Poiyomi (9.3 / 10.x), lilToon, Unity-Chan Toon Shader (UTS2/3), Silent's Cel Shading (SCSS), Mochie, Unity Standard / URP Lit, XSToon, and Arktoon. Handles cutout lashes, two-sided clothes, glass visors, and Japanese material names automatically.
- **Builds 4 lightweight UE5 materials** — Covers opaque cel & PBR surfaces, cutout/two-sided fabrics, translucent glass visors, and inverted-hull outlines. Automatically adapts to both standard Legacy materials and UE 5.7–5.9 Substrate projects, and because none of the masters use static switches, every material instance compiles fast and stays tiny.
- **Packs textures & flips normals** — Combines Metallic, Roughness/Smoothness, and AO maps into UE5 linear MRO textures (including Mochie packed maps and Unity albedo-alpha smoothness) and converts Unity OpenGL normals to UE5 DirectX automatically.
- **Generates clean outlines in Blender** — Welds smooth normals across UV seams in Blender 4.x and 5.2 LTS so inverted-hull outlines never crack, masks delicate areas like eyes and mouths, and preserves all ARKit blendshapes and VRChat `vrc.v_*` lip-sync visemes.

---

## Quickstart

Everything runs on stock Python 3.10+ straight from a clone, or you can install the CLI commands with `pip`:

```bash
pip install git+https://github.com/green-notes/CrossShade-UE5.git
# Optional: add Pillow if you need 16-bit, interlaced, or non-PNG texture inputs
pip install "crossshade-ue5[pillow] @ git+https://github.com/green-notes/CrossShade-UE5.git"
```

### 1. Convert Your Unity `.mat` Files

Try it right away on the 7 included sample `.mat` files:

```bash
python tools/extract_unity_mat_preset.py \
  ue5/examples/sample_unity_mats/*.mat \
  --material-dir /Game/Characters/MyHero/Materials \
  --texture-dir /Game/Characters/MyHero/Textures \
  --prefix MI_Hero_ \
  --output my_preset.json \
  --outline-output my_outline.json
```

When converting a real Unity / VCC project, pass `--unity-project path/to/UnityProject` so textures are wired into `textures_to_import` (with automatic normal-map green-channel flipping). You can also add `--pack-textures-dir packed_mro` to pack MRO maps automatically and `--per-slot-outlines` if different parts of your character use different ink colors.

Want to start from a ready-made preset instead? Check the [VRChat & BOOTH Porting Guide](docs/vrchat-booth-guide.md) ([日本語版](docs/vrchat-booth-guide.ja.md)) and the archetype templates in [`ue5/examples/vrchat_booth/`](ue5/examples/vrchat_booth/).

### 2. Build Outlines in Blender *(Optional)*

```bash
blender --background --python blender/build_inverted_hull_outline.py -- \
  --input path/to/character.blend \
  --output path/to/character_outlined.fbx \
  --config my_outline.json \
  --width-unit m --fbx-scale 1.0
```

Use `--width-unit m --fbx-scale 1.0` for standard meter-scale VRChat/BOOTH rigs (~1.6 units tall in Blender), or `--width-unit cm --fbx-scale 0.01` for UE5 centimeter-scale rigs (~160 units tall). All Blender Shape Keys (VRChat visemes and ARKit blendshapes) are preserved and transferred onto the outline automatically — just enable **Import Morph Targets** when importing the FBX into Unreal Engine.

### 3. Build the Materials in Unreal Engine 5

Enable the **Python Editor Script Plugin** (`Edit → Plugins`), open `Window → Output Log`, switch the command box from `Cmd` to **Python**, and run:

```python
import os, sys
os.environ["CROSSSHADE_CONFIG"] = "path/to/my_preset.json"
sys.argv = ["build_materials.py"]
exec(open("path/to/CrossShade-UE5/ue5/build_materials.py", encoding="utf-8").read(), {"__file__": "path/to/CrossShade-UE5/ue5/build_materials.py", "__name__": "__main__"})
```

Prefer headless batch/CI execution? Run it through `UnrealEditor-Cmd.exe`:

```bash
UnrealEditor-Cmd.exe path/to/MyProject.uproject \
  -ExecutePythonScript="ue5/build_materials.py --config path/to/my_preset.json" \
  -stdout -utf8output -unattended -nop4
```

*For regular UE5 projects, you're done here.* (If your project uses Virtual Texturing, set `"require_no_virtual_textures": false` in your preset JSON.) If you specifically need **SM5-only inline cooked shaders** (for example, UE 5.4 game mods), see the [SM5 Inline Cooking Guide](docs/sm5-inline-cooking.md).

---

## Supported Shaders

The converter auto-detects the source shader per file (`--shader auto`), or you can pick one explicitly:

| Unity / VRChat Shader | Flag | What Transfers |
|---|---|---|
| **Poiyomi Toon 9.3 / 10.x** | `poiyomi` | Ramp, Multilayer, Wrapped, Skin, Cloth, Flat, Realistic PBR, 2nd shadow, rim, MatCap, emission, cutouts, two-sided cloth, glass visors, outlines |
| **lilToon 1.x / 2.x** | `liltoon` | Official GUID variants, 1st/2nd/3rd shadow bands, AO shift, rim, MatCap, emission, cutouts, two-sided cloth, glass/gem visors, outlines |
| **UTS2 / UTS3 (Unity-Chan Toon)** | `uts` | 1st/2nd shade steps & feathers, rim & Antipodean shadow-side rim, MatCap, emission, cutouts, two-sided cloth, `mm → cm` outlines |
| **Silent's Cel Shading (SCSS)** | `scss` | Crosstone & Lightramp, Fresnel rim, MatCap, emission, cutouts, two-sided cloth, tinted & solid outlines |
| **Mochie Uber & Standard** | `mochie` | Cel & PBR workflows, packed-map channel swapping, rim, MatCap, emission, cutouts, two-sided cloth, outlines |
| **Unity Standard & URP Lit** | `standard` | Native UE5 Deferred PBR, metallic/smoothness & albedo-alpha packing, cutouts, two-sided surfaces, transparent glass |
| **XSToon 3.0 & Arktoon** | `auto` | Lightweight auto-detection for core shadows, rim, MatCap, cutouts, two-sided cloth, and outlines |

VRChat-only runtime effects (AudioLink, GrabPass refraction, and geometry-shader fur) don't exist in standard UE5 materials — when they appear in a `.mat` file, the converter logs a clear warning instead of failing silently. See the [Technical Reference](docs/reference.md) for the complete property-by-property table.

---

## The Four Master Materials

![CrossShade-UE5 4-Mode Shader Showcase](docs/images/showcase.png)

*Blender Cycles overview of the four main surface looks: cel-shaded ink, soft wrapped diffuse, realistic metallic PBR, and spherical MatCap glass.*

- **`M_CrossShade_Surface`** — Main opaque shader supporting 7 dynamic shading styles (TextureRamp, Multilayer cel with up to 3 shadow bands, Wrapped, Skin subsurface wrap, Flat, Realistic Deferred PBR, and Cloth velvet sheen), plus rim light, Antipodean shadow-side rim, upright MatCap, and emission.
- **`M_CrossShade_Masked`** — Two-sided cutout & thin-cloth shader sharing all 7 shading styles with per-instance `AlphaCutoff` (`0.0` for solid two-sided capes/skirts, `0.4–0.5` for eyelashes and hair cards) and proper backface lighting.
- **`M_CrossShade_Visor`** — Translucent glass and visor shader using a UE5 Z-up spherical MatCap and grazing Fresnel rim.
- **`M_CrossShade_Outline`** — Unlit backface outline shader supporting solid black ink, base-color-tinted anime ink, and glowing outlines.

All four masters compile with zero static switches across Legacy and Substrate UE5 projects, and cook inline on UE 5.4.4 (`PCD3D_SM5`) to ~246 KB combined. Exact compatibility details, cooked sizes, and the full parameter table live in the [Technical Reference](docs/reference.md).

---

## Common Questions

- **Do VRChat lip-sync visemes and ARKit facial blendshapes survive the Blender outline step?**
  Yes. `build_inverted_hull_outline.py` preserves all Shape Keys by default and transfers their deltas onto the extruded outline shell so outlines move cleanly with facial expressions. Just check **Import Morph Targets** when importing the FBX into UE5.
- **Which Unreal Engine 5 versions and Substrate settings are supported?**
  CrossShade-UE5 supports **Unreal Engine 5.0 through 5.9**. It is live-verified on **UE 5.4.4** (`PCD3D_SM5` inline cook & Legacy) and **UE 5.9.0** (both native **Substrate** and **Legacy** modes), automatically detecting `r.Substrate` at build time (`"material_backend": "auto"`), with UE 5.5–5.8 parity and automatic backward-compatibility fallbacks for UE 5.0–5.3. See the [Technical Reference](docs/reference.md) for the full matrix.
- **How do I run the tests?**
  No Unreal Engine or Blender install is needed — just run `python -m unittest discover -s tests -v`.

---

## Guides, Technical Reference & AI Agents

**For Artists & Developers**
- [VRChat & BOOTH Porting Guide](docs/vrchat-booth-guide.md) ([日本語版](docs/vrchat-booth-guide.ja.md)) — Step-by-step walkthrough, ready-made presets, texture recipes, and scale cheat sheet
- [Troubleshooting](docs/troubleshooting.md) — Fixes for common Unreal, normal map, MatCap, cutout, and Blender outline issues
- [SM5 Inline Cooking Guide](docs/sm5-inline-cooking.md) — Settings and audit checklist for `PCD3D_SM5`-only builds and UE 5.4 mods
- [Architecture & Shading Math](docs/architecture.md) — How the hybrid PBR/stylized split, Z-up MatCap, and welded hulls work under the hood
- [Contributing](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md)

**Technical Reference & AI Coding Agents**
- [Technical Reference (`docs/reference.md`)](docs/reference.md) — Full shader conversion table, SM5 cooked sizes, every material parameter, and repo layout
- [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md) · [`skills/crossshade-ue5/SKILL.md`](skills/crossshade-ue5/SKILL.md) — Machine-readable context, repo invariants, and portable agent skill
- [`schemas/preset.schema.json`](schemas/preset.schema.json) · [`schemas/outline_config.schema.json`](schemas/outline_config.schema.json) — JSON Schemas for IDE validation and autocomplete

---

> **Notice:** CrossShade-UE5 is an independent, clean-room MIT project containing only original scripts, HLSL, procedural previews, synthetic sample fixtures, and documentation. It is not affiliated with or endorsed by Poiyomi, lilToon, UTS / Unity-Chan Toon Shader, Silent's Cel Shading Shader, Mochie, Unity Technologies, Epic Games / Unreal Engine, Blender, VRChat, or BOOTH / pixiv. All trademarks belong to their respective owners.

Released under the [MIT License](LICENSE).
