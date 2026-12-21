# CrossShade-UE5 — Agent Instructions

CrossShade-UE5 is an MIT-licensed, clean-room Unreal Engine 5 (`5.0–5.9`, Legacy & Native Substrate, incl. verified UE 5.4.4 `PCD3D_SM5` inline cook and UE 5.9.0) stylized & hybrid-PBR shader, Blender 4.x/5.2.3 LTS watertight inverted-hull outline, and multi-shader Unity/VRChat `.mat` preset toolkit. All CLI tools and tests use **Python 3.10+ standard library only** (zero required third-party dependencies), and `ue5/build_materials.py` preserves **Python 3.9 runtime syntax compatibility** for UE 5.1–5.3 Editor Python.

## Repository Map

- `ue5/build_materials.py` — UE 5.0–5.9 Editor Python builder for 4 zero-static-switch Masters (`M_CrossShade_Surface`, `M_CrossShade_Masked`, `M_CrossShade_Visor`, `M_CrossShade_Outline`) across Legacy (`MSM_DefaultLit`/`MSM_Unlit`) and UE 5.7–5.9 Substrate (`MP_FRONT_MATERIAL` via `"material_backend": "auto" | "legacy" | "substrate"`) plus `MI_*` instances; also runs `--dry-run` outside UE5.
- `ue5/hlsl/` — Canonical Custom HLSL sources (`crossshade_surface.hlsl`, `crossshade_visor_matcap.hlsl`, `crossshade_outline.hlsl`).
- `ue5/examples/` — Validated JSON presets (`preset_character_toon.json`, `preset_masked_cutout.json`, `preset_realistic_pbr.json`, `preset_wrapped_ramp.json`, `outline_config.json`) and 7 synthetic MIT `.mat` fixtures in `sample_unity_mats/`.
- `blender/build_inverted_hull_outline.py` — Blender 4.x/5.2.3 LTS watertight inverted-hull outline CLI (`cm` and `m` scene units).
- `tools/extract_unity_mat_preset.py` (`crossshade-extract`) — Multi-shader Unity `.mat` YAML -> UE5 preset & Blender outline config converter.
- `tools/pack_mro.py` (`crossshade-pack-mro`) — Pure-stdlib 8-bit PNG MRO channel packer (`R=Metal, G=Rough, B=AO`) and OpenGL->DirectX normal Y-flipper (optional Pillow fallback).
- `tools/audit_cooked_sm5.py` (`crossshade-audit-sm5`) — Cooked UE 5.4 `PCD3D_SM5`-only `.uexp` and `ShaderArchive` auditor.
- `schemas/` — Draft 2020-12 JSON Schemas (`preset.schema.json`, `outline_config.schema.json`).
- `skills/crossshade-ue5/SKILL.md` — Portable end-to-end porting skill for AI coding agents.
- `docs/` — `reference.md` (full technical/parameter/shader reference), `vrchat-booth-guide.md` (`.ja.md`), `architecture.md`, `sm5-inline-cooking.md`, `troubleshooting.md`, and visuals in `images/`.
- `tests/` — Stdlib `unittest` suites (`test_tools.py`, `test_extractors.py`, `test_pack_and_audit.py`, `test_discoverability.py`).

## Mandatory Commands

Run the full test suite before completing any change (no UE5 or Blender install needed):

```bash
python -m unittest discover -s tests -v
```

Validate presets and sample extraction end-to-end:

```bash
python ue5/build_materials.py --config ue5/examples/preset_character_toon.json --dry-run
python ue5/build_materials.py --config ue5/examples/preset_masked_cutout.json --dry-run
python tools/extract_unity_mat_preset.py ue5/examples/sample_unity_mats/*.mat --shader auto --output /tmp/preset.json --outline-output /tmp/outline.json
```

## Non-Negotiable Invariants

1. **7-Block HLSL <-> `FALLBACK_HLSL` 1:1 Sync**: Every `// BEGIN_CUSTOM_EXPR:<NAME>` ... `// END_CUSTOM_EXPR:<NAME>` block (`SURFACE_MRO_PBR`, `SURFACE_LIGHTMAP`, `SURFACE_ALBEDO`, `SURFACE_SHADE`, `MATCAP_UV`, `VISOR_COMBINE`, `OUTLINE_COLOR`) in `ue5/hlsl/*.hlsl` MUST match `FALLBACK_HLSL` in `ue5/build_materials.py` byte-for-byte (`OPTIONAL_OUTLINE_WPO` is GUI-only). Enforced by `tests/test_tools.py`.
2. **Zero Static Switches across Legacy & Substrate (`PCD3D_SM5` & `MP_FRONT_MATERIAL`)**: Never add `MaterialExpressionStaticSwitchParameter` or `StaticComponentMaskParameter` nodes to any Legacy or Substrate Master Material or Material Instance. Keep `virtual_texture_streaming = False`, use built-in `/Engine/` default textures only, compute `fwidth()` unconditionally, wire `MaterialExpressionEyeAdaptationInverse` via destination pin `""` (empty string) across UE 5.0–5.9, preserve the UE 5.0–5.3 `_make_sky_light_illuminance()` fallback, and never wrap `SubstrateUnlitBSDF` in `MaterialExpressionSubstrateWeight` on `BLEND_TRANSLUCENT`.
3. **Schema Parity**: Any top-level option (such as `material_backend`) or parameter added to `MASTER_PARAMETER_SCHEMA` in `ue5/build_materials.py` or `DEFAULT_OUTLINE_CONFIG` in `blender/build_inverted_hull_outline.py` MUST be reflected in `schemas/preset.schema.json` or `schemas/outline_config.schema.json` (enforced by `tests/test_discoverability.py`).
4. **Zero Required Third-Party Dependencies & Python 3.9 UE Builder Hygiene**: `tools/*.py`, `ue5/build_materials.py` (dry-run/validation helpers), `blender/build_inverted_hull_outline.py` (pure-math helpers), and `tests/*.py` must run under stock Python 3.10–3.13 with `Pillow` absent; additionally, `ue5/build_materials.py` must avoid Python 3.10+ runtime syntax (such as runtime `X | Y` type unions or `match/case`) so it executes cleanly inside UE 5.1–5.3's bundled Python 3.9.
5. **LF Line Endings**: Keep all text/code/YAML/JSON/markdown files LF-only per `.gitattributes`.
6. **Strict Clean-Room Policy**: Never commit proprietary shader source code (Poiyomi, lilToon, UTS, SCSS, Mochie, Unity shaders), third-party avatars/models, game files, AES keys, or local machine paths (OS drive paths or user home directories). Only public serialized `.mat` YAML property names, original math, and synthetic MIT fixtures are permitted.
