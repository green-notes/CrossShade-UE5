"""Unit tests for CrossShade-UE5.

Covers:
  - tools/extract_unity_mat_preset.py:
      * IEC 61966-2-1 sRGB <-> linear conversion
      * Unity .mat YAML parsing & .meta GUID resolution
      * All 7 native ShadingModes (TextureRamp, MultilayerMath + 3rd band, Wrapped, Skin, Flat, Realistic, Cloth)
      * Fallback warnings for ShadeMap/SDF, AudioLink, GrabPass, and multi-color outlines
      * Automated textures_to_import + flip_green_channel when --unity-project resolves files
      * Full RGB ShadowColor/ShadowBorderColor, 2nd shadow band, _Color tint, Rim, Opaque MatCap
      * Translucent Visor MatCap & cm/m outline unit configs
  - ue5/build_materials.py:
      * Preset schema validation (including legacy "toon" role alias)
      * All 8 HLSL custom-expression blocks synced 1:1 with ue5/hlsl/*.hlsl
      * All example presets in ue5/examples/ validate & dry-run cleanly
  - blender/build_inverted_hull_outline.py:
      * Welded smooth normals across split UV seams, Newell normals, BFS masking
      * Native Shape Key / Morph Target coordinate transfer onto extruded outline vertices
      * width_unit cm/m scale resolution & config validation
  - CPU reference math verification:
      * RGB Multilayer Math, 2nd shadow band, Wrapped diffuse, TextureRamp, Flat, Realistic EffPBR
      * Left-handed Z-up MatCap UV handedness (+right -> U=1, +up -> V=0 top, pole NaN guard)
      * Tinted & emissive outline color evaluation
  - Python AST + py_compile validation across every .py file in the repository
"""

from __future__ import annotations

import ast
import importlib.util
import json
import math
import py_compile
import tempfile
import unittest
from pathlib import Path
from typing import Any, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"Failed to create spec for {path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


extract_mod = _load_module("extract_unity_mat_preset", "tools/extract_unity_mat_preset.py")
ue5_mod = _load_module("build_materials", "ue5/build_materials.py")
blender_mod = _load_module("build_inverted_hull_outline", "blender/build_inverted_hull_outline.py")


SAMPLE_BODY_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  serializedVersion: 8
  m_Name: HeroBody
  m_Shader: {fileID: 4800000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}
  m_ValidKeywords:
  - _OUTLINES
  - POI_RIM
  m_CustomRenderQueue: 2000
  stringTagMap:
    RenderType: Opaque
  m_SavedProperties:
    serializedVersion: 3
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 11111111111111111111111111111111, type: 3}
        m_Scale: {x: 1, y: 1}
        m_Offset: {x: 0, y: 0}
    m_Ints:
    - _LightingMode: 1
    - _EnableOutlines: 1
    m_Floats:
    - _Mode: 0
    - _ShadowBorder: 0.279
    - _ShadowBlur: 0.359
    - _ShadowStrength: 1.0
    - _Shadow2ndBorder: 0.12
    - _Shadow2ndBlur: 0.08
    - _ShadowBorderMapToggle: 1
    - _ShadowPostAO: 0
    - _EnableRimLighting: 1
    - _RimStrength: 0.35
    - _RimWidth: 0.4
    - _RimSharpness: 0.8
    - _RimEnableLighting: 1
    - _LineWidth: 0.21
    - _OutlineTintMix: 0.5
    - _OutlineEmission: 0.0
    - _BumpScale: 1.0
    m_Colors:
    - _Color: {r: 0.9, g: 1.0, b: 0.95, a: 1}
    - _ShadowColor: {r: 0.7, g: 0.75, b: 0.85, a: 1}
    - _ShadowBorderColor: {r: 0.9, g: 0.6, b: 0.55, a: 1}
    - _Shadow2ndColor: {r: 0.35, g: 0.3, b: 0.5, a: 0.6}
    - _ShadowAOShift: {r: 0.3, g: 1.0, b: 0.0, a: 0.0}
    - _RimColor: {r: 1.0, g: 0.95, b: 0.85, a: 1}
    - _LineColor: {r: 0, g: 0, b: 0, a: 1}
"""

SAMPLE_CLOTH_FLAT_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: HeroCloth
  m_Shader: {fileID: 4800000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}
  m_ValidKeywords:
  - _LIGHTINGMODE_FLAT
  - _OUTLINES
  m_CustomRenderQueue: 2000
  stringTagMap:
    RenderType: Opaque
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 22222222222222222222222222222222, type: 3}
        m_Scale: {x: 1, y: 1}
        m_Offset: {x: 0, y: 0}
    - _BumpMap:
        m_Texture: {fileID: 2800000, guid: 33333333333333333333333333333333, type: 3}
        m_Scale: {x: 1, y: 1}
        m_Offset: {x: 0, y: 0}
    m_Floats:
    - _Mode: 0
    - _LightingMode: 5
    - _EnableOutlines: 1
    - _LineWidth: 0.15
    - _BumpScale: 0.35
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _LineColor: {r: 0, g: 0, b: 0, a: 1}
"""

SAMPLE_VISOR_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: HeroVisor
  m_Shader: {fileID: 4800000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}
  m_ValidKeywords:
  - POI_MATCAP0
  m_CustomRenderQueue: 3000
  stringTagMap:
    RenderType: Transparent
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 44444444444444444444444444444444, type: 3}
        m_Scale: {x: 1, y: 1}
        m_Offset: {x: 0, y: 0}
    - _Matcap:
        m_Texture: {fileID: 2800000, guid: 55555555555555555555555555555555, type: 3}
        m_Scale: {x: 1, y: 1}
        m_Offset: {x: 0, y: 0}
    m_Floats:
    - _Mode: 3
    - _MatCapEnable: 1
    - _MatcapAddToLight: 0.65
    - _EnableOutlines: 0
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 0.7451}
"""

SAMPLE_REALISTIC_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: HeroArmorPBR
  m_ValidKeywords:
  - _LIGHTINGMODE_REALISTIC
  - POI_MATCAP0
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 66666666666666666666666666666666, type: 3}
    - _Matcap:
        m_Texture: {fileID: 2800000, guid: 55555555555555555555555555555555, type: 3}
    m_Floats:
    - _Mode: 0
    - _LightingMode: 6
    - _Metallic: 0.85
    - _Smoothness: 0.75
    - _MatcapEnable: 1
    - _MatcapAdd: 0.3
    - _EnableOutlines: 0
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _MatcapColor: {r: 0.8, g: 0.9, b: 1.0, a: 1}
"""

SAMPLE_WRAPPED_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: HeroPlush
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 11111111111111111111111111111111, type: 3}
    m_Floats:
    - _Mode: 0
    - _LightingMode: 2
    - _LightingWrappedWrap: 0.85
    - _LightingGradientStart: 0.05
    - _LightingGradientEnd: 0.65
    m_Colors:
    - _LightingShadowColor: {r: 0.6, g: 0.65, b: 0.8, a: 1}
"""

SAMPLE_RAMP_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: HeroRamp
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 11111111111111111111111111111111, type: 3}
    - _ToonRamp:
        m_Texture: {fileID: 2800000, guid: 77777777777777777777777777777777, type: 3}
    m_Floats:
    - _Mode: 0
    - _LightingMode: 0
    - _ShadowOffset: 0.05
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
"""

SAMPLE_UNSUPPORTED_SKIN_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: HeroSkin
  m_ValidKeywords:
  - AUDIOLINK
  m_SavedProperties:
    m_Floats:
    - _Mode: 0
    - _LightingMode: 3
    - _EnableOutlines: 1
    - _LineWidth: 0.18
    m_Colors:
    - _LineColor: {r: 0.5, g: 0.1, b: 0.1, a: 1}
"""


class TestColorAndMatExtractor(unittest.TestCase):
    def test_srgb_linear_roundtrip_and_reference_values(self) -> None:
        self.assertEqual(extract_mod.srgb_to_linear(0.0), 0.0)
        self.assertAlmostEqual(extract_mod.srgb_to_linear(1.0), 1.0, places=7)
        self.assertAlmostEqual(extract_mod.srgb_to_linear(0.04045), 0.04045 / 12.92, places=7)
        self.assertAlmostEqual(extract_mod.srgb_to_linear(0.8113), 0.6232, delta=0.001)
        self.assertAlmostEqual(extract_mod.srgb_to_linear(0.8392), 0.6724, delta=0.001)
        for sample in (0.0, 0.01, 0.04045, 0.25, 0.5, 0.8113, 1.0):
            lin = extract_mod.srgb_to_linear(sample)
            back = extract_mod.linear_to_srgb(lin)
            self.assertAlmostEqual(back, sample, places=6)

    def test_parse_and_convert_all_supported_and_fallback_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "Assets" / "Textures"
            assets.mkdir(parents=True)

            guid_to_tex = {
                "11111111111111111111111111111111": "Char_Body_Bc.png",
                "22222222222222222222222222222222": "Char_Cloth_Bc.png",
                "33333333333333333333333333333333": "Char_Cloth_N.png",
                "44444444444444444444444444444444": "Char_Visor_Bc.png",
                "55555555555555555555555555555555": "Char_Visor_MatCap.png",
                "66666666666666666666666666666666": "Char_Armor_Bc.png",
                "77777777777777777777777777777777": "Char_ToonRamp.png",
            }
            for guid, fname in guid_to_tex.items():
                (assets / fname).write_bytes(b"")
                (assets / f"{fname}.meta").write_text(
                    f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8"
                )

            mats_dir = root / "mats"
            mats_dir.mkdir()
            mat_files = []
            for fname, content in [
                ("Body.mat", SAMPLE_BODY_MAT),
                ("Cloth.mat", SAMPLE_CLOTH_FLAT_MAT),
                ("Visor.mat", SAMPLE_VISOR_MAT),
                ("Armor.mat", SAMPLE_REALISTIC_MAT),
                ("Plush.mat", SAMPLE_WRAPPED_MAT),
                ("Ramp.mat", SAMPLE_RAMP_MAT),
                ("Skin.mat", SAMPLE_UNSUPPORTED_SKIN_MAT),
            ]:
                p = mats_dir / fname
                p.write_text(content, encoding="utf-8")
                mat_files.append(p)

            preset_out = root / "out" / "preset.json"
            outline_out = root / "out" / "outline.json"
            rc = extract_mod.main(
                [
                    *[str(p) for p in mat_files],
                    "--output",
                    str(preset_out),
                    "--outline-output",
                    str(outline_out),
                    "--unity-project",
                    str(root),
                    "--material-dir",
                    "/Game/Characters/Demo/Materials",
                    "--texture-dir",
                    "/Game/Characters/Demo/Textures",
                    "--prefix",
                    "MI_Demo_",
                    "--outline-units",
                    "m",
                ]
            )
            self.assertEqual(rc, 0)

            preset = json.loads(preset_out.read_text(encoding="utf-8"))
            outline = json.loads(outline_out.read_text(encoding="utf-8"))

            # Cross-validate generated configs against both UE5 and Blender validators
            self.assertEqual(ue5_mod.validate_preset(preset), [])
            self.assertEqual(blender_mod.validate_config(outline), [])
            self.assertEqual(outline["width_unit"], "m")

            mats = preset["materials"]

            # 1. Multilayer Math + RGB shadows + 2nd band + Rim + _Color tint
            body = mats["MI_Demo_HeroBody"]
            self.assertEqual(body["master"], "surface")
            self.assertEqual(body["scalars"]["ShadingMode"], 1.0)
            self.assertEqual(body["scalars"]["UseMRO"], 0.0)
            self.assertAlmostEqual(body["scalars"]["Shadow2ndStrength"], 0.6, places=4)
            self.assertAlmostEqual(body["scalars"]["RimStrength"], 0.35, places=4)
            self.assertAlmostEqual(
                body["vectors"]["ShadowColor"][2], extract_mod.srgb_to_linear(0.85), places=5
            )
            self.assertGreater(body["vectors"]["ShadowColor"][2], body["vectors"]["ShadowColor"][0])
            self.assertGreater(
                body["vectors"]["ShadowBorderColor"][0], body["vectors"]["ShadowBorderColor"][2]
            )
            self.assertAlmostEqual(
                body["vectors"]["TintColor"][0], extract_mod.srgb_to_linear(0.9), places=5
            )

            # 2. Flat lighting
            cloth = mats["MI_Demo_HeroCloth"]
            self.assertEqual(cloth["scalars"]["ShadingMode"], 5.0)
            self.assertAlmostEqual(cloth["scalars"]["NormalStrength"], 0.35, places=4)

            # 3. Translucent Visor MatCap
            visor = mats["MI_Demo_HeroVisor"]
            self.assertEqual(visor["master"], "visor")
            self.assertAlmostEqual(visor["scalars"]["OpacityVal"], 0.7451, places=4)
            self.assertEqual(visor["textures"]["MatCap"], "T_Char_Visor_MatCap")

            # 4. Realistic PBR + Opaque MatCap
            armor = mats["MI_Demo_HeroArmorPBR"]
            self.assertEqual(armor["scalars"]["ShadingMode"], 6.0)
            self.assertEqual(armor["scalars"]["PBRMix"], 1.0)
            self.assertAlmostEqual(armor["scalars"]["MetallicValue"], 0.85, places=4)
            self.assertAlmostEqual(armor["scalars"]["RoughnessValue"], 0.25, places=4)
            self.assertAlmostEqual(armor["scalars"]["MatCapAdd"], 0.3, places=4)
            self.assertEqual(armor["textures"]["MatCap"], "T_Char_Visor_MatCap")

            # 5. Wrapped Diffuse
            plush = mats["MI_Demo_HeroPlush"]
            self.assertEqual(plush["scalars"]["ShadingMode"], 2.0)
            self.assertAlmostEqual(plush["scalars"]["WrappedWrap"], 0.85, places=4)
            self.assertAlmostEqual(plush["scalars"]["WrappedGradEnd"], 0.65, places=4)

            # 6. TextureRamp
            ramp = mats["MI_Demo_HeroRamp"]
            self.assertEqual(ramp["scalars"]["ShadingMode"], 0.0)
            self.assertEqual(ramp["textures"]["RampTex"], "T_Char_ToonRamp")
            self.assertAlmostEqual(ramp["scalars"]["RampOffset"], 0.05, places=4)

            # 7. Native Skin mode (3.0, zero mode fallback warning) + AudioLink + multi-color outline warnings
            skin = mats["MI_Demo_HeroSkin"]
            self.assertEqual(skin["scalars"]["ShadingMode"], 3.0)
            warnings = preset.get("conversion_warnings", [])
            self.assertFalse(any("Poiyomi _LightingMode=3" in w for w in warnings))
            self.assertTrue(any("AudioLink" in w for w in warnings))
            self.assertTrue(any("Multiple distinct outline colors" in w for w in warnings))

            # Auto-populated textures_to_import from --unity-project with flip_green_channel on N and clamp on MatCap/Ramp
            imports = {item["asset_name"]: item for item in preset["textures_to_import"]}
            self.assertIn("T_Char_Cloth_N", imports)
            self.assertTrue(imports["T_Char_Cloth_N"].get("flip_green_channel"))
            self.assertFalse(imports["T_Char_Cloth_N"].get("srgb"))
            self.assertTrue(imports["T_Char_Visor_MatCap"].get("clamp"))
            self.assertTrue(imports["T_Char_ToonRamp"].get("clamp"))
            self.assertFalse(any("MI_Demo_HeroCloth: Normal map detected" in w for w in warnings))

            # Outline MI carries tint mix from first outlined slot
            ol_mi = mats["MI_Demo_Outline"]
            self.assertEqual(ol_mi["master"], "outline")
            self.assertAlmostEqual(ol_mi["scalars"]["OutlineTintMix"], 0.5, places=4)


class TestUE5PresetAndHLSL(unittest.TestCase):
    def test_all_example_presets_validate_and_dry_run_pass(self) -> None:
        examples_dir = REPO_ROOT / "ue5" / "examples"
        preset_files = sorted(examples_dir.glob("preset_*.json"))
        self.assertGreaterEqual(len(preset_files), 3)
        for preset_path in preset_files:
            config = json.loads(preset_path.read_text(encoding="utf-8"))
            self.assertEqual(ue5_mod.validate_preset(config), [], f"Preset failed: {preset_path.name}")
            rc = ue5_mod.main(["--config", str(preset_path), "--dry-run"])
            self.assertEqual(rc, 0, f"Dry-run failed: {preset_path.name}")

        outline_cfg = json.loads((examples_dir / "outline_config.json").read_text(encoding="utf-8"))
        self.assertEqual(blender_mod.validate_config(outline_cfg), [])

    def test_legacy_toon_role_alias_accepted(self) -> None:
        cfg = {
            "material_dir": "/Game/Test/Materials",
            "masters": {"toon": "M_LegacyToon", "outline": "M_LegacyOut", "visor": "M_LegacyVisor"},
            "materials": {
                "MI_Test": {"master": "toon", "scalars": {"ShadingMode": 1.0}},
            },
        }
        self.assertEqual(ue5_mod.validate_preset(cfg), [])
        self.assertEqual(ue5_mod.resolve_master_names(cfg)["surface"], "M_LegacyToon")

    def test_preset_validation_rejects_invalid_inputs(self) -> None:
        bad_cfg = {
            "material_dir": "Relative/NotGame",
            "materials": {
                "MI_Bad": {
                    "master": "unknown_master",
                    "scalars": {},
                },
                "MI_BadParam": {
                    "master": "surface",
                    "scalars": {"NonExistentScalar": 1.0, "ShadowBorder": True},
                    "vectors": {"ShadowColor": [1.0, 2.0]},
                },
            },
        }
        errs = ue5_mod.validate_preset(bad_cfg)
        self.assertGreaterEqual(len(errs), 4)

    def test_resolve_texture_asset_path(self) -> None:
        self.assertEqual(
            ue5_mod.resolve_texture_asset_path("T_Body_Bc", "/Game/Hero/Textures/"),
            "/Game/Hero/Textures/T_Body_Bc",
        )
        self.assertEqual(
            ue5_mod.resolve_texture_asset_path("/Engine/EngineResources/WhiteSquareTexture", "/Game/Hero/Textures"),
            "/Engine/EngineResources/WhiteSquareTexture",
        )

    def test_hlsl_files_sync_and_structure(self) -> None:
        hlsl_dir = REPO_ROOT / "ue5" / "hlsl"
        loaded = ue5_mod.load_hlsl_snippets(hlsl_dir)
        self.assertEqual(len(loaded), 7)
        for key, fallback_code in ue5_mod.FALLBACK_HLSL.items():
            self.assertEqual(
                loaded[key],
                fallback_code,
                f"HLSL drift detected between ue5/hlsl/*.hlsl and FALLBACK_HLSL['{key}']",
            )

        required_files = [
            "crossshade_surface.hlsl",
            "crossshade_visor_matcap.hlsl",
            "crossshade_outline.hlsl",
        ]
        for fname in required_files:
            text = (hlsl_dir / fname).read_text(encoding="utf-8")
            self.assertTrue(text.strip(), f"{fname} must not be empty")
            self.assertEqual(text.count("{"), text.count("}"), f"Unbalanced braces in {fname}")
            self.assertEqual(text.count("("), text.count(")"), f"Unbalanced parens in {fname}")

        surface_text = (hlsl_dir / "crossshade_surface.hlsl").read_text(encoding="utf-8")
        for sym in (
            "fwidth",
            "smoothstep",
            "AtmDir",
            "AtmCol",
            "ShadingMode",
            "UseMRO",
            "ShadowBorderColor",
            "Shadow2ndColor",
            "Shadow3rdColor",
            "WrappedWrap",
            "shadeSkin",
            "shadeCloth",
            "RampRGB",
            "RimStrength",
            "AntiRimStrength",
            "AntiRimColor",
            "MatCapAdd",
            "EyeAdaptationInverse",
        ):
            self.assertIn(sym, surface_text)

        visor_text = (hlsl_dir / "crossshade_visor_matcap.hlsl").read_text(encoding="utf-8")
        for sym in ("0.999", "cross(vv, worldViewUp)", "0.5 - dot(worldViewUp, vn)", "FresnelRimStrength"):
            self.assertIn(sym, visor_text)

        outline_text = (hlsl_dir / "crossshade_outline.hlsl").read_text(encoding="utf-8")
        for sym in ("OutlineTintMix", "OutlineEmission", "OutlineWPOStrength", "VertexNormalWS", "VertexColorR"):
            self.assertIn(sym, outline_text)


class TestBlenderOutlineMath(unittest.TestCase):
    def test_width_unit_resolution(self) -> None:
        self.assertEqual(blender_mod.resolve_width_scale("cm"), 1.0)
        self.assertAlmostEqual(blender_mod.resolve_width_scale("m"), 0.01, places=7)
        with self.assertRaises(ValueError):
            blender_mod.resolve_width_scale("inches")

    def test_pos_key_welding(self) -> None:
        k1 = blender_mod.pos_key((1.0002, 2.0000, -3.0001), weld_tolerance=0.01)
        k2 = blender_mod.pos_key((1.0004, 1.9999, -3.0002), weld_tolerance=0.01)
        k3 = blender_mod.pos_key((1.05, 2.0, -3.0), weld_tolerance=0.01)
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, k3)

    def test_newell_polygon_normal_and_winding(self) -> None:
        quad_ccw = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        quad_cw = list(reversed(quad_ccw))
        n_ccw = blender_mod.compute_polygon_normal_newell(quad_ccw)
        n_cw = blender_mod.compute_polygon_normal_newell(quad_cw)
        self.assertAlmostEqual(n_ccw[2], 1.0, places=6)
        self.assertAlmostEqual(n_cw[2], -1.0, places=6)

    def test_welded_normals_across_split_uv_seam(self) -> None:
        coords = [
            (-1.0, 0.0, 0.0),
            (0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (-1.0, 1.0, 0.0),
            (0.0, 0.0, 0.0),
            (0.0, 0.0, -1.0),
            (0.0, 1.0, -1.0),
            (0.0, 1.0, 0.0),
        ]
        polys = [[0, 1, 2, 3], [4, 5, 6, 7]]
        normals = blender_mod.compute_angle_weighted_welded_normals(coords, polys, weld_tolerance=0.01)
        expected = 1.0 / math.sqrt(2.0)
        for vi in (1, 4, 2, 7):
            nx, ny, nz = normals[vi]
            self.assertAlmostEqual(nx, expected, places=5)
            self.assertAlmostEqual(ny, 0.0, places=5)
            self.assertAlmostEqual(nz, expected, places=5)
        self.assertEqual(normals[1], normals[4])
        self.assertEqual(normals[2], normals[7])

    def test_boundary_bfs_and_masks(self) -> None:
        polys = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6]]
        adj = blender_mod.build_vertex_adjacency(polys)
        bverts = blender_mod.find_open_boundary_vertices(polys)
        self.assertEqual(bverts, {0, 1, 2, 3, 4, 5, 6, 7})

        hops = blender_mod.bfs_hops({0}, adj, max_hops=4)
        self.assertEqual((hops[0], hops[1], hops[2], hops[3]), (0, 1, 2, 3))

        ramp = [0.0, 0.0, 0.2, 0.6]
        self.assertEqual(blender_mod.evaluate_hop_mask(0, ramp), 0.0)
        self.assertAlmostEqual(blender_mod.evaluate_hop_mask(2, ramp), 0.2, places=6)
        self.assertEqual(blender_mod.evaluate_hop_mask(4, ramp), 1.0)

        self.assertEqual(blender_mod.evaluate_bone_weight_mask(0.0, 0.02, 0.14), 1.0)
        self.assertEqual(blender_mod.evaluate_bone_weight_mask(0.14, 0.02, 0.14), 0.0)
        self.assertAlmostEqual(blender_mod.evaluate_bone_weight_mask(0.08, 0.02, 0.14), 0.5, places=6)

    def test_transfer_shape_key_coords_preserves_deltas_and_watertight_seams(self) -> None:
        # Verts 1 and 2 are coincident across a split UV seam and share a welded extrusion offset.
        basis = [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
        ]
        viseme_aa = [
            (0.0, 0.0, -0.02),
            (1.0, 0.01, -0.03),
            (1.0, 0.01, -0.03),
        ]
        chained_smile = [
            (0.0, 0.0, -0.01),
            (1.04, 0.02, -0.015),
            (1.04, 0.02, -0.015),
        ]
        outline_offsets = [
            (0, (-0.002, 0.0, 0.0)),
            (1, (0.0014, 0.0014, 0.0)),
            (2, (0.0014, 0.0014, 0.0)),
        ]

        out_basis = blender_mod.transfer_shape_key_coords(basis, outline_offsets)
        out_aa = blender_mod.transfer_shape_key_coords(viseme_aa, outline_offsets)
        out_smile = blender_mod.transfer_shape_key_coords(chained_smile, outline_offsets)

        self.assertEqual(len(out_basis), len(basis) + len(outline_offsets))
        # Base vertices are preserved identically
        self.assertEqual(out_basis[:3], basis)
        self.assertEqual(out_aa[:3], viseme_aa)

        # Outline vertices receive exact rest offset, so relative morph deltas (key - basis)
        # and chained relative deltas (smile - aa) match the source vertices identically.
        for o_idx, (src_vi, offset) in enumerate(outline_offsets):
            ov = len(basis) + o_idx
            for axis in range(3):
                self.assertAlmostEqual(out_basis[ov][axis], basis[src_vi][axis] + offset[axis], places=7)
                self.assertAlmostEqual(
                    out_aa[ov][axis] - out_basis[ov][axis],
                    viseme_aa[src_vi][axis] - basis[src_vi][axis],
                    places=7,
                )
                self.assertAlmostEqual(
                    out_smile[ov][axis] - out_aa[ov][axis],
                    chained_smile[src_vi][axis] - viseme_aa[src_vi][axis],
                    places=7,
                )

        # Welded UV seam pair (outline verts 4 and 5) stays watertight across all morph keys
        self.assertEqual(out_basis[4], out_basis[5])
        self.assertEqual(out_aa[4], out_aa[5])
        self.assertEqual(out_smile[4], out_smile[5])

    def test_outline_config_validation(self) -> None:
        self.assertEqual(blender_mod.validate_config(blender_mod.DEFAULT_OUTLINE_CONFIG), [])
        self.assertEqual(blender_mod.validate_config({"preserve_shape_keys": True}), [])
        self.assertEqual(blender_mod.validate_config({"preserve_shape_keys": False}), [])
        bad_sk = blender_mod.validate_config({"preserve_shape_keys": "yes"})
        self.assertTrue(any("preserve_shape_keys" in e for e in bad_sk))
        bad_sk_int = blender_mod.validate_config({"preserve_shape_keys": 1})
        self.assertTrue(any("preserve_shape_keys" in e for e in bad_sk_int))
        self.assertEqual(
            blender_mod.validate_config({"slots": {"Body": {"width": 0.12, "outline_material": "MI_Body_Outline"}}}),
            [],
        )
        bad_ol_mat = blender_mod.validate_config({"slots": {"Body": {"width": 0.12, "outline_material": ""}}})
        self.assertTrue(any("outline_material" in e for e in bad_ol_mat))
        bad = {
            "width_unit": "mm",
            "weld_tolerance": -0.1,
            "default_width": -1.0,
            "slots": {"Body": {"width": -0.2, "weight_r": 2.0}},
            "boundary_hop_ramp": [-0.5, 1.5],
            "bone_mask_min_weight": 0.5,
            "bone_mask_full_weight": 0.2,
        }
        errs = blender_mod.validate_config(bad)
        self.assertGreaterEqual(len(errs), 6)


class TestShaderMathReferenceParity(unittest.TestCase):
    @staticmethod
    def _eval_surface_rgb(
        ndotl: float,
        shading_mode: float = 1.0,
        ao: float = 1.0,
        use_pre_step_ao: float = 1.0,
        ao_min: float = 0.3,
        ao_max: float = 1.0,
        shadow_border: float = 0.279,
        shadow_blur: float = 0.359,
        shadow_strength: float = 1.0,
        shadow_color: Tuple[float, float, float] = (0.6231937, 0.6231937, 0.6231937),
        shadow_border_color: Tuple[float, float, float] = (0.6724432, 0.6724432, 0.6724432),
        shadow_3rd_border: float = 0.0,
        shadow_3rd_blur: float = 0.1,
        shadow_3rd_strength: float = 0.0,
        shadow_3rd_color: Tuple[float, float, float] = (0.25, 0.25, 0.35),
        wrapped_wrap: float = 0.5,
        wrapped_start: float = 0.0,
        wrapped_end: float = 0.5,
        ramp_rgb: Tuple[float, float, float] = (1.0, 1.0, 1.0),
        fresnel_raw: float = 0.0,
    ) -> Tuple[float, float, float]:
        sat = lambda x: max(0.0, min(1.0, x))
        lerp = lambda a, b, w: a + (b - a) * w
        sstep = lambda e0, e1, v: (lambda u: u * u * (3.0 - 2.0 * u))(sat((v - e0) / max(e1 - e0, 1e-6)))
        ao_remap = lerp(1.0, sat((ao - ao_min) / max(ao_max - ao_min, 0.001)), sat(use_pre_step_ao))
        light_map = sat(ndotl * 0.5 + 0.5) * ao_remap
        s_str = sat(shadow_strength)
        shadow_floor = tuple(lerp(1.0, c, s_str) for c in shadow_color)

        wrap_amt = max(wrapped_wrap, 0.0)
        wrapped = sat((ndotl + wrap_amt) / (1.0 + wrap_amt))
        g_s = sat(wrapped_start)
        g_e = max(sat(wrapped_end), g_s + 0.001)
        wf = sstep(g_s, g_e, wrapped) * ao_remap
        shade_wrapped = tuple(lerp(shadow_floor[i], 1.0, wf) for i in range(3))

        if shading_mode < 0.5:
            ramp_lum = 0.2126 * ramp_rgb[0] + 0.7152 * ramp_rgb[1] + 0.0722 * ramp_rgb[2]
            return tuple(
                lerp(1.0, ramp_rgb[i] * lerp(shadow_color[i], 1.0, sat(ramp_lum)), s_str)
                for i in range(3)
            )
        if 1.5 <= shading_mode < 2.5:
            return shade_wrapped
        if 2.5 <= shading_mode < 3.5:
            skin_wrap = (wrap_amt + 0.35, wrap_amt + 0.14, wrap_amt)
            skin_factor = tuple(
                sstep(g_s, g_e, sat((ndotl + skin_wrap[i]) / (1.0 + skin_wrap[i]))) * ao_remap
                for i in range(3)
            )
            skin_bell = sat(4.0 * skin_factor[1] * (1.0 - skin_factor[1]))
            return tuple(
                lerp(shadow_floor[i], 1.0, sat(skin_factor[i] + shadow_border_color[i] * skin_bell * 0.25))
                for i in range(3)
            )
        if 4.5 <= shading_mode < 6.5:
            return (1.0, 1.0, 1.0)
        if shading_mode >= 6.5:
            cloth_sheen = (fresnel_raw ** 3) * sat(ndotl * 0.5 + 0.5) * ao_remap
            return tuple(shade_wrapped[i] + shadow_border_color[i] * cloth_sheen * 0.45 for i in range(3))

        bmin = sat(shadow_border - shadow_blur * 0.5)
        bmax = sat(shadow_border + shadow_blur * 0.5)
        t1 = sstep(bmin, bmax + 0.0001, light_map)
        ml = tuple(
            lerp(shadow_floor[i], 1.0, sat(t1 + shadow_border_color[i] * t1 * (1.0 - t1)))
            for i in range(3)
        )
        if shadow_3rd_strength > 0.0:
            b3min = sat(shadow_3rd_border - shadow_3rd_blur * 0.5)
            b3max = sat(shadow_3rd_border + shadow_3rd_blur * 0.5)
            t3 = sstep(b3min, b3max + 0.0001, light_map)
            band3 = tuple(lerp(ml[i], shadow_3rd_color[i], sat(shadow_3rd_strength) * s_str) for i in range(3))
            ml = tuple(lerp(band3[i], ml[i], t3) for i in range(3))
        return ml

    @staticmethod
    def _eval_upright_matcap_uv(v: Tuple[float, float, float], n: Tuple[float, float, float]) -> Tuple[float, float]:
        vv = blender_mod.vec_normalize(v)
        vn = blender_mod.vec_normalize(n)
        up_ref = (0.0, 0.0, 1.0) if abs(vv[2]) < 0.999 else (0.0, 1.0, 0.0)
        d = blender_mod.vec_dot(vv, up_ref)
        wvu = blender_mod.vec_normalize((up_ref[0] - vv[0] * d, up_ref[1] - vv[1] * d, up_ref[2] - vv[2] * d))
        # cross(vv, worldViewUp) -> UE5 left-handed screen-right
        wvr = blender_mod.vec_normalize(
            (
                vv[1] * wvu[2] - vv[2] * wvu[1],
                vv[2] * wvu[0] - vv[0] * wvu[2],
                vv[0] * wvu[1] - vv[1] * wvu[0],
            )
        )
        u = max(0.0, min(1.0, blender_mod.vec_dot(wvr, vn) * 0.5 + 0.5))
        v_coord = max(0.0, min(1.0, 0.5 - blender_mod.vec_dot(wvu, vn) * 0.5))
        return (u, v_coord)

    def test_multilayer_wrapped_ramp_and_flat_curves(self) -> None:
        # Multilayer Math greyscale parity
        self.assertAlmostEqual(self._eval_surface_rgb(-1.0)[0], 0.6231937, places=5)
        self.assertAlmostEqual(self._eval_surface_rgb(1.0)[0], 1.0, places=5)
        mid = self._eval_surface_rgb(-0.442)
        self.assertAlmostEqual(mid[0], 0.8749, delta=0.002)

        # Multilayer Math colored RGB shadow border lifts warm R > cool B at midpoint
        rgb_mid = self._eval_surface_rgb(
            -0.442,
            shadow_color=(0.4, 0.45, 0.65),
            shadow_border_color=(0.95, 0.35, 0.25),
        )
        self.assertGreater(rgb_mid[0] - 0.4, rgb_mid[2] - 0.65)

        # Wrapped diffuse smoothly spans shadow floor -> 1.0
        w_dark = self._eval_surface_rgb(-1.0, shading_mode=2.0, shadow_color=(0.5, 0.5, 0.7))
        w_lit = self._eval_surface_rgb(1.0, shading_mode=2.0, shadow_color=(0.5, 0.5, 0.7))
        self.assertAlmostEqual(w_dark[2], 0.7, places=5)
        self.assertAlmostEqual(w_lit[0], 1.0, places=5)

        # TextureRamp with white shadow tint returns exact ramp RGB
        r_out = self._eval_surface_rgb(
            0.0, shading_mode=0.0, shadow_color=(1.0, 1.0, 1.0), ramp_rgb=(0.55, 0.45, 0.75)
        )
        self.assertAlmostEqual(r_out[0], 0.55, places=6)
        self.assertAlmostEqual(r_out[2], 0.75, places=6)

        # Flat mode returns (1, 1, 1)
        self.assertEqual(self._eval_surface_rgb(-1.0, shading_mode=5.0), (1.0, 1.0, 1.0))

        # 3rd shadow band deepens shadows below Shadow3rdBorder without altering lit side
        ml_3rd_dark = self._eval_surface_rgb(
            -1.0,
            shading_mode=1.0,
            shadow_3rd_border=0.15,
            shadow_3rd_blur=0.05,
            shadow_3rd_strength=0.8,
            shadow_3rd_color=(0.1, 0.1, 0.2),
        )
        ml_3rd_lit = self._eval_surface_rgb(
            1.0,
            shading_mode=1.0,
            shadow_3rd_border=0.15,
            shadow_3rd_blur=0.05,
            shadow_3rd_strength=0.8,
            shadow_3rd_color=(0.1, 0.1, 0.2),
        )
        self.assertLess(ml_3rd_dark[0], 0.3)
        self.assertAlmostEqual(ml_3rd_lit[0], 1.0, places=5)

        # Skin mode (3): warm subsurface R > G > B bleed across terminator, exact floor/lit endpoints
        skin_mid = self._eval_surface_rgb(
            -0.3,
            shading_mode=3.0,
            shadow_color=(0.5, 0.5, 0.5),
            shadow_border_color=(0.8, 0.3, 0.2),
        )
        self.assertGreater(skin_mid[0], skin_mid[1])
        self.assertGreater(skin_mid[1], skin_mid[2])
        self.assertAlmostEqual(self._eval_surface_rgb(-1.0, shading_mode=3.0, shadow_color=(0.5, 0.5, 0.5))[0], 0.5, places=5)
        self.assertAlmostEqual(self._eval_surface_rgb(1.0, shading_mode=3.0, shadow_color=(0.5, 0.5, 0.5))[0], 1.0, places=5)

        # Cloth mode (7): grazing velvet sheen lifts lit edges, stays clean in deep shadow
        cloth_center = self._eval_surface_rgb(0.5, shading_mode=7.0, fresnel_raw=0.0)
        cloth_grazing = self._eval_surface_rgb(0.5, shading_mode=7.0, fresnel_raw=0.95)
        cloth_dark_grazing = self._eval_surface_rgb(-1.0, shading_mode=7.0, shadow_color=(0.4, 0.4, 0.5), fresnel_raw=0.95)
        self.assertGreater(cloth_grazing[0], cloth_center[0] + 0.1)
        self.assertAlmostEqual(cloth_dark_grazing[0], 0.4, places=5)

    def test_upright_matcap_uv_handedness_v_flip_and_pole_guard(self) -> None:
        # Camera at (-X) looking toward (+X) -> V = (-1, 0, 0), UE5 screen-right = +Y, screen-up = +Z
        u_c, v_c = self._eval_upright_matcap_uv((-1.0, 0.0, 0.0), (-1.0, 0.0, 0.0))
        self.assertAlmostEqual(u_c, 0.5, places=6)
        self.assertAlmostEqual(v_c, 0.5, places=6)

        # Normal pointing screen-right (+Y) -> U = 1.0, V = 0.5
        u_r, v_r = self._eval_upright_matcap_uv((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        self.assertAlmostEqual(u_r, 1.0, places=6)
        self.assertAlmostEqual(v_r, 0.5, places=6)

        # Normal pointing straight up (+Z) -> top of UE5 Texture2D: U = 0.5, V = 0.0
        u_top, v_top = self._eval_upright_matcap_uv((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        self.assertAlmostEqual(u_top, 0.5, places=6)
        self.assertAlmostEqual(v_top, 0.0, places=6)

        # Normal pointing straight down (-Z) -> bottom of UE5 Texture2D: U = 0.5, V = 1.0
        u_bot, v_bot = self._eval_upright_matcap_uv((-1.0, 0.0, 0.0), (0.0, 0.0, -1.0))
        self.assertAlmostEqual(u_bot, 0.5, places=6)
        self.assertAlmostEqual(v_bot, 1.0, places=6)

        # Zenith & nadir pole cameras must remain finite (no NaN)
        for pole_v in ((0.0, 0.0, 1.0), (0.0, 0.0, -1.0)):
            pu, pv = self._eval_upright_matcap_uv(pole_v, (1.0, 0.0, 0.0))
            self.assertTrue(math.isfinite(pu) and math.isfinite(pv))
            self.assertTrue(0.0 <= pu <= 1.0 and 0.0 <= pv <= 1.0)


class TestPythonSyntaxAndCompile(unittest.TestCase):
    def test_all_python_files_parse_and_compile(self) -> None:
        py_files = sorted(REPO_ROOT.rglob("*.py"))
        self.assertGreaterEqual(len(py_files), 4)
        for py_path in py_files:
            source = py_path.read_text(encoding="utf-8")
            ast.parse(source, filename=str(py_path))
            py_compile.compile(str(py_path), doraise=True)

    def test_build_materials_is_python_39_compatible(self) -> None:
        """ue5/build_materials.py must run on UE 5.1-5.3's bundled Python 3.9 runtime."""
        bm_path = REPO_ROOT / "ue5" / "build_materials.py"
        source = bm_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(bm_path), feature_version=(3, 9))
        # Ensure no runtime union types (X | Y) inside isinstance()/issubclass() calls
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in (
                "isinstance",
                "issubclass",
            ):
                if len(node.args) >= 2:
                    self.assertFalse(
                        isinstance(node.args[1], ast.BinOp) and isinstance(node.args[1].op, ast.BitOr),
                        f"Runtime PEP 604 union in {node.func.id}() at line {node.lineno} breaks Python 3.9",
                    )


if __name__ == "__main__":
    unittest.main()
