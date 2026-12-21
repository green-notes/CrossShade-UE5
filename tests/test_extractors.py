"""Comprehensive unit tests for multi-shader Unity `.mat` extraction in CrossShade-UE5.

Covers:
  - Auto-detection & explicit `--shader` overrides across all supported shader families:
      * Poiyomi Toon 9.3 / 10.x (`_RimBlur`, `_RimLightColor`, `_MochieBRDF`, Fur/GrabPass)
      * lilToon 1.x / 2.x (GUID & fingerprint detection, `lts_o` outline GUID with `_UseOutline=0`,
        `_ShadowAOShift` affine scale/offset -> min/max remap, `_ShadowBorderRange=0` guard,
        MatCap blend modes 0/1/2/3 & Lite, translucent/Refraction/Gem -> visor, Fur/AudioLink/3rd band)
      * UTS2 / UTS3 (mm -> cm `_Outline_Width * 0.1`, 1st/2nd shade steps & feathers, Rim, MatCap,
        TransClipping -> visor, `_1st_ShadeMap` / antipodean rim warnings)
      * Silent's Cel Shading Shader / SCSS (Crosstone vs Lightramp, swapped `_FresnelWidth`/`_FresnelStrength`,
        lowercase `_outline_width`, `_OutlineMode` Tinted vs Colored, ClipSpace warning)
      * Mochie Uber (cel Math/Ramp, Flat, PBR, `_Glossiness` == Roughness vs `_UseSmoothMap=1`,
        `_OutlineThicc * _OutlineMult`) & Mochie Standard (`_PrimaryWorkflow`, `_SmoothnessToggle`,
        `_PackedMap` R<->B swap hint)
      * Unity Built-in Standard (`fileID: 46`) & URP Lit (`_BaseMap`, `_Smoothness`, `_Surface=1` -> visor)
      * Lightweight `auto` detection for XSToon 3.0 & Arktoon (ensuring Arktoon is not misdetected as lilToon)
  - Universal AO/MRO packing warnings (`tools/pack_mro.py`, `UseMRO = 1.0`) and OpenGL -> DirectX normal
    green-channel flip warnings (`--flip-normal-y`, `flip_green_channel`), plus unassigned `{fileID: 0}` guard
  - End-to-end validation of all 7 sample fixtures in `ue5/examples/sample_unity_mats/` (including
    `LilToonLashesCutout.mat` -> `masked` with `AlphaCutoff=0.4`) against both
    `ue5/build_materials.py:validate_preset` (+ `--dry-run`) and
    `blender/build_inverted_hull_outline.py:validate_config`
  - Cutout / Alpha-Clipped & Two-Sided Opaque (`_Cull == 0`) auto-routing to `master: "masked"`
    across Poiyomi, lilToon, UTS2/3, SCSS, Mochie Uber/Standard, and Unity Standard / URP Lit
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_MATS_DIR = REPO_ROOT / "ue5" / "examples" / "sample_unity_mats"


def _load_module(name: str, rel_path: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"Failed to create spec for {path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


extract_mod = _load_module("extract_unity_mat_preset_ext", "tools/extract_unity_mat_preset.py")
ue5_mod = _load_module("build_materials_ext", "ue5/build_materials.py")
blender_mod = _load_module("build_inverted_hull_outline_ext", "blender/build_inverted_hull_outline.py")


POIYOMI_10_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  serializedVersion: 8
  m_Name: Poi10Armor
  m_Shader: {fileID: 4800000, guid: a1111111111111111111111111111111, type: 3}
  m_ValidKeywords:
  - _LIGHTINGMODE_REALISTIC
  - POI_RIM
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: b1111111111111111111111111111111, type: 3}
    - _BumpMap:
        m_Texture: {fileID: 0}
    - _FurMask:
        m_Texture: {fileID: 2800000, guid: b2222222222222222222222222222222, type: 3}
    m_Floats:
    - _LightingMode: 6
    - _MochieBRDF: 1
    - _MochieMetallicMultiplier: 0.9
    - _MochieRoughnessMultiplier: 0.8
    - _EnableRimLighting: 1
    - _RimStrength: 0.4
    - _RimWidth: 0.35
    - _RimBlur: 0.25
    - _EnableGrabpass: 1
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _RimLightColor: {r: 0.7, g: 0.9, b: 1.0, a: 1}
"""

LILTOON_FULL_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: LilHero
  m_Shader: {fileID: 4800000, guid: efa77a80ca0344749b4f19fdd5891cbe, type: 3}
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: c1111111111111111111111111111111, type: 3}
    - _BumpMap:
        m_Texture: {fileID: 2800000, guid: c2222222222222222222222222222222, type: 3}
    - _ShadowBorderMask:
        m_Texture: {fileID: 2800000, guid: c3333333333333333333333333333333, type: 3}
    - _MatCapTex:
        m_Texture: {fileID: 2800000, guid: c4444444444444444444444444444444, type: 3}
    - _EmissionMap:
        m_Texture: {fileID: 2800000, guid: c5555555555555555555555555555555, type: 3}
    - _OutlineTex:
        m_Texture: {fileID: 2800000, guid: c6666666666666666666666666666666, type: 3}
    m_Ints:
    - _lilToonVersion: 40
    - _UseShadow: 1
    - _UseBumpMap: 1
    - _UseReflection: 1
    - _UseRim: 1
    - _UseMatCap: 1
    - _MatCapBlendMode: 2
    - _UseEmission: 1
    - _UseOutline: 0
    - _OutlineLitApplyTex: 1
    - _UseAudioLink: 1
    - _UseGlitter: 1
    m_Floats:
    - _BumpScale: 0.75
    - _Metallic: 0.25
    - _Smoothness: 0.8
    - _ShadowBorder: 0.45
    - _ShadowBlur: 0.12
    - _ShadowStrength: 0.9
    - _ShadowBorderRange: 0.0
    - _Shadow2ndBorder: 0.2
    - _Shadow2ndBlur: 0.08
    - _ShadowPostAO: 0
    - _RimBorder: 0.6
    - _RimBlur: 0.25
    - _RimEnableLighting: 1.0
    - _MatCapBlend: 0.5
    - _EmissionBlend: 0.8
    - _OutlineWidth: 0.12
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _ShadowColor: {r: 0.7, g: 0.72, b: 0.85, a: 1}
    - _ShadowBorderColor: {r: 1.0, g: 0.1, b: 0.0, a: 1}
    - _Shadow2ndColor: {r: 0.4, g: 0.4, b: 0.6, a: 0.7}
    - _Shadow3rdColor: {r: 0.2, g: 0.2, b: 0.3, a: 0.3}
    - _ShadowAOShift: {r: 2.0, g: -0.5, b: 1.0, a: 0.0}
    - _RimColor: {r: 1.0, g: 0.95, b: 0.9, a: 0.6}
    - _MatCapColor: {r: 1.0, g: 1.0, b: 1.0, a: 0.8}
    - _EmissionColor: {r: 0.2, g: 0.9, b: 1.0, a: 0.5}
    - _OutlineColor: {r: 0.1, g: 0.08, b: 0.12, a: 1}
"""

LILTOON_TRANS_GEM_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: LilGem
  m_Shader: {fileID: 4800000, guid: a8d94439709469942bc7dcc9156ba110, type: 3}
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: c1111111111111111111111111111111, type: 3}
    - _MatCapTex:
        m_Texture: {fileID: 2800000, guid: c4444444444444444444444444444444, type: 3}
    m_Ints:
    - _TransparentMode: 6
    - _UseMatCap: 1
    - _MatCapBlendMode: 1
    m_Floats:
    - _MatCapBlend: 0.75
    m_Colors:
    - _Color: {r: 0.7, g: 0.95, b: 1.0, a: 0.62}
    - _MatCapColor: {r: 1, g: 1, b: 1, a: 1}
"""

LILTOON_UNLIT_FUR_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: LilFurFlat
  m_Shader: {fileID: 4800000, guid: 55706696b2bdb5d4d8541b89e17085c8, type: 3}
  m_SavedProperties:
    m_Ints:
    - _TransparentMode: 4
    - _UseShadow: 0
    m_Floats:
    - _AsUnlit: 1.0
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
"""

UTS_FULL_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: UTSJacket
  m_SavedProperties:
    m_TexEnvs:
    - _BaseMap:
        m_Texture: {fileID: 2800000, guid: d1111111111111111111111111111111, type: 3}
    - _1st_ShadeMap:
        m_Texture: {fileID: 2800000, guid: d2222222222222222222222222222222, type: 3}
    - _NormalMap:
        m_Texture: {fileID: 2800000, guid: d3333333333333333333333333333333, type: 3}
    - _Set_1st_ShadePosition:
        m_Texture: {fileID: 2800000, guid: d4444444444444444444444444444444, type: 3}
    - _MatCap_Sampler:
        m_Texture: {fileID: 2800000, guid: d5555555555555555555555555555555, type: 3}
    - _Emissive_Tex:
        m_Texture: {fileID: 2800000, guid: d6666666666666666666666666666666, type: 3}
    m_Floats:
    - _BaseColor_Step: 0.55
    - _BaseShade_Feather: 0.04
    - _ShadeColor_Step: 0.2
    - _1st2nd_Shades_Feather: 0.03
    - _BumpScale: 0.8
    - _Is_NormalMapToBase: 1
    - _RimLight: 1
    - _RimLight_InsideMask: 0.35
    - _RimLight_FeatherOff: 1
    - _LightDirection_MaskOn: 1
    - _Add_Antipodean_RimLight: 1
    - _MatCap: 1
    - _Is_BlendAddToMatCap: 0
    - _Outline_Width: 2.5
    - _Is_BlendBaseColor: 1
    m_Colors:
    - _BaseColor: {r: 1, g: 1, b: 1, a: 1}
    - _1st_ShadeColor: {r: 0.7, g: 0.72, b: 0.8, a: 1}
    - _2nd_ShadeColor: {r: 0.45, g: 0.48, b: 0.58, a: 1}
    - _RimLightColor: {r: 1, g: 0.9, b: 0.8, a: 1}
    - _MatCapColor: {r: 0.9, g: 0.9, b: 1.0, a: 1}
    - _Outline_Color: {r: 0.1, g: 0.1, b: 0.1, a: 1}
    - _Emissive_Color: {r: 0.0, g: 0.6, b: 0.9, a: 1}
"""

SCSS_LIGHTRAMP_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: SCSSCloak
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: e1111111111111111111111111111111, type: 3}
    - _Ramp:
        m_Texture: {fileID: 2800000, guid: e2222222222222222222222222222222, type: 3}
    - _ShadowMask:
        m_Texture: {fileID: 2800000, guid: e3333333333333333333333333333333, type: 3}
    - _Matcap1:
        m_Texture: {fileID: 2800000, guid: e4444444444444444444444444444444, type: 3}
    - _Matcap2:
        m_Texture: {fileID: 2800000, guid: e5555555555555555555555555555555, type: 3}
    m_Floats:
    - _Mode: 0
    - _Shadow: 0.65
    - _ShadowLift: 0.08
    - _UseFresnel: 2
    - _FresnelWidth: 0.55
    - _FresnelStrength: 0.3
    - _Matcap1Strength: 0.5
    - _Matcap1Blend: 1
    - _OutlineMode: 2
    - _OutlineCalculationMode: 1
    - _outline_width: 0.24
    - _UseEmissiveAudiolink: 1
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _FresnelTint: {r: 0.9, g: 0.95, b: 1.0, a: 1}
    - _outline_color: {r: 0.0, g: 0.0, b: 0.0, a: 1}
"""

MOCHIE_UBER_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: MochieJacket
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: f1111111111111111111111111111111, type: 3}
    - _BumpMap:
        m_Texture: {fileID: 2800000, guid: f2222222222222222222222222222222, type: 3}
    - _Matcap:
        m_Texture: {fileID: 2800000, guid: f3333333333333333333333333333333, type: 3}
    m_Floats:
    - _BlendMode: 0
    - _RenderMode: 1
    - _ShadowToggle: 1
    - _ShadowMode: 0
    - _RampPos: 0.1
    - _RampWidth0: 0.15
    - _ShadowStr: 0.9
    - _Metallic: 0.3
    - _Glossiness: 0.25
    - _UseSmoothMap: 0
    - _RimLighting: 1
    - _RimStr: 0.6
    - _RimWidth: 0.4
    - _RimEdge: 0.15
    - _MatcapToggle: 1
    - _MatcapBlending: 1
    - _MatcapStr: 0.45
    - _EmissionToggle: 1
    - _EmissIntensity: 1.5
    - _OutlineThicc: 0.15
    - _OutlineMult: 2.0
    - _ApplyAlbedoTint: 1
    - _ApplyOutlineEmiss: 1
    - _AudioLinkToggle: 1
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _ShadowTint: {r: 0.6, g: 0.65, b: 0.8, a: 1}
    - _RimCol: {r: 0.8, g: 0.95, b: 1.0, a: 1}
    - _MatcapColor: {r: 1, g: 1, b: 1, a: 1}
    - _EmissionColor: {r: 0.3, g: 0.8, b: 1.0, a: 1}
    - _OutlineCol: {r: 0.0, g: 0.0, b: 0.0, a: 1}
"""

MOCHIE_STANDARD_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: MochieMetal
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: f4444444444444444444444444444444, type: 3}
    - _NormalMap:
        m_Texture: {fileID: 2800000, guid: f5555555555555555555555555555555, type: 3}
    - _PackedMap:
        m_Texture: {fileID: 2800000, guid: f6666666666666666666666666666666, type: 3}
    m_Floats:
    - _BlendMode: 0
    - _PrimaryWorkflow: 1
    - _PackedMetallicStrength: 0.92
    - _PackedRoughnessStrength: 0.78
    - _SmoothnessToggle: 1
    - _NormalStrength: 0.9
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
"""

URP_LIT_GLASS_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: URPGlass
  m_Shader: {fileID: 4800000, guid: 933532a4fcc9baf4fa0491de14d08ed7, type: 3}
  stringTagMap:
    RenderType: Transparent
  m_SavedProperties:
    m_TexEnvs:
    - _BaseMap:
        m_Texture: {fileID: 2800000, guid: a9999999999999999999999999999999, type: 3}
    m_Floats:
    - _Surface: 1
    - _Smoothness: 0.9
    m_Colors:
    - _BaseColor: {r: 0.8, g: 0.95, b: 1.0, a: 0.45}
"""

URP_LIT_OPAQUE_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: URPMetal
  m_Shader: {fileID: 4800000, guid: 933532a4fcc9baf4fa0491de14d08ed7, type: 3}
  m_SavedProperties:
    m_TexEnvs:
    - _BaseMap:
        m_Texture: {fileID: 2800000, guid: a8888888888888888888888888888888, type: 3}
    - _OcclusionMap:
        m_Texture: {fileID: 2800000, guid: a7777777777777777777777777777777, type: 3}
    m_Floats:
    - _Surface: 0
    - _WorkflowMode: 0
    - _Metallic: 0.75
    - _Smoothness: 0.65
    - _SmoothnessTextureChannel: 1
    - _UseEmissionIntensity: 1
    - _EmissionIntensity: 2.5
    m_Colors:
    - _BaseColor: {r: 0.9, g: 0.9, b: 0.95, a: 1.0}
    - _EmissionColor: {r: 0.2, g: 0.8, b: 1.0, a: 1.0}
"""

XSTOON_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: XSToonHero
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 91111111111111111111111111111111, type: 3}
    m_Floats:
    - _ShadowType: 2
    - _ShadowRange: 0.45
    - _ShadowSharpness: 0.8
    - _RimIntensity: 0.4
    - _RimRange: 0.35
    - _RimSharpness: 0.6
    - _OutlineWidth: 0.16
    - _OutlineAlbedoTint: 0.5
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _ShadowColor: {r: 0.65, g: 0.7, b: 0.82, a: 1}
    - _OutlineColor: {r: 0, g: 0, b: 0, a: 1}
"""

ARKTOON_MAT = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!21 &2100000
Material:
  m_Name: ArktoonHero
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 92222222222222222222222222222222, type: 3}
    m_Floats:
    - _Shadowborder: 0.42
    - _ShadowborderBlur: 0.08
    - _ShadowStrength: 0.85
    - _UseRim: 1
    - _RimBlend: 0.5
    - _UseOutline: 1
    - _OutlineWidth: 0.14
    - _OutlineTextureColorRate: 0.6
    m_Colors:
    - _Color: {r: 1, g: 1, b: 1, a: 1}
    - _ShadowColor: {r: 0.68, g: 0.7, b: 0.8, a: 1}
    - _OutlineColor: {r: 0, g: 0, b: 0, a: 1}
"""


def _wrap_single_preset(mi_name: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "schema_version": 2,
        "material_dir": "/Game/Test/Materials",
        "texture_dir": "/Game/Test/Textures",
        "masters": {
            "surface": "M_CrossShade_Surface",
            "masked": "M_CrossShade_Masked",
            "outline": "M_CrossShade_Outline",
            "visor": "M_CrossShade_Visor",
        },
        "textures_to_import": [],
        "materials": {mi_name: spec},
    }


class TestMultiShaderAutoDetectionAndConversion(unittest.TestCase):
    def test_poiyomi_10_rim_blur_mochie_brdf_and_unassigned_bump(self) -> None:
        parsed = extract_mod.parse_unity_mat_yaml(POIYOMI_10_MAT)
        self.assertEqual(extract_mod.detect_shader_type(parsed), "poiyomi")
        spec, outline, warnings = extract_mod.convert_mat_to_ue5_spec(parsed, "MI_Poi10Armor")

        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_Poi10Armor", spec)), [])
        self.assertIsNone(outline)
        self.assertEqual(spec["scalars"]["ShadingMode"], 6.0)
        self.assertEqual(spec["scalars"]["PBRMix"], 1.0)
        self.assertAlmostEqual(spec["scalars"]["MetallicValue"], 0.9, places=4)
        self.assertAlmostEqual(spec["scalars"]["RoughnessValue"], 0.2, places=4)
        # Poiyomi 10.0 _RimBlur = 0.25 -> RimSharpness = 0.75, color from _RimLightColor
        self.assertAlmostEqual(spec["scalars"]["RimSharpness"], 0.75, places=4)
        self.assertAlmostEqual(spec["vectors"]["RimColor"][0], extract_mod.srgb_to_linear(0.7), places=5)
        # Warnings for GrabPass & Fur, and NO normal-flip warning because _BumpMap is unassigned {fileID: 0}
        self.assertTrue(any("GrabPass" in w for w in warnings))
        self.assertTrue(any("Fur" in w for w in warnings))
        self.assertFalse(any("OpenGL" in w for w in warnings))

    def test_liltoon_full_ao_remap_outline_guid_and_warnings(self) -> None:
        parsed = extract_mod.parse_unity_mat_yaml(LILTOON_FULL_MAT)
        self.assertEqual(extract_mod.detect_shader_type(parsed), "liltoon")
        spec, outline, warnings = extract_mod.convert_mat_to_ue5_spec(parsed, "MI_LilHero")

        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_LilHero", spec)), [])
        self.assertEqual(spec["master"], "surface")
        self.assertEqual(spec["scalars"]["ShadingMode"], 1.0)
        # _ShadowBorderRange == 0 suppresses lilToon's red default _ShadowBorderColor
        self.assertEqual(spec["vectors"]["ShadowBorderColor"], [0.0, 0.0, 0.0, 1.0])
        # Affine _ShadowAOShift (scale=2.0, offset=-0.5) -> [0.25, 0.75]
        self.assertEqual(spec["scalars"]["UsePreStepAO"], 1.0)
        self.assertAlmostEqual(spec["scalars"]["AOShiftMin"], 0.25, places=4)
        self.assertAlmostEqual(spec["scalars"]["AOShiftMax"], 0.75, places=4)
        # Reflection metallic/smoothness
        self.assertAlmostEqual(spec["scalars"]["MetallicValue"], 0.25, places=4)
        self.assertAlmostEqual(spec["scalars"]["RoughnessValue"], 0.2, places=4)
        # Rim mapping: width = 1 - 0.6 = 0.4, sharpness = 1 - 0.25 = 0.75, strength = _RimColor.a = 0.6
        self.assertAlmostEqual(spec["scalars"]["RimStrength"], 0.6, places=4)
        self.assertAlmostEqual(spec["scalars"]["RimWidth"], 0.4, places=4)
        self.assertAlmostEqual(spec["scalars"]["RimSharpness"], 0.75, places=4)
        # Screen MatCap -> MatCapAdd = _MatCapBlend * _MatCapColor.a = 0.5 * 0.8 = 0.4 + warning
        self.assertAlmostEqual(spec["scalars"]["MatCapAdd"], 0.4, places=4)
        # Emission = 0.8 * 0.5 = 0.4
        self.assertAlmostEqual(spec["scalars"]["EmissionStrength"], 0.4, places=4)
        # Outline enabled via official lts_o GUID despite _UseOutline == 0
        self.assertIsNotNone(outline)
        assert outline is not None
        self.assertAlmostEqual(outline["width"], 0.12, places=5)
        self.assertAlmostEqual(outline["tint_mix"], 1.0, places=4)
        # 3rd shadow band mapped natively (no longer omitted!)
        self.assertAlmostEqual(spec["scalars"]["Shadow3rdStrength"], 0.3, places=4)
        self.assertIn("Shadow3rdColor", spec["vectors"])
        # Warnings
        self.assertTrue(any("AudioLink" in w for w in warnings))
        self.assertTrue(any("Glitter" in w for w in warnings))
        self.assertFalse(any("3rd shadow" in w for w in warnings))
        self.assertTrue(any("Screen" in w for w in warnings))
        self.assertTrue(any("pack_mro.py" in w and "UseMRO = 1.0" in w for w in warnings))
        self.assertTrue(any("flip_green_channel" in w and "--flip-normal-y" in w for w in warnings))

    def test_liltoon_translucent_gem_and_fur_unlit(self) -> None:
        gem_parsed = extract_mod.parse_unity_mat_yaml(LILTOON_TRANS_GEM_MAT)
        self.assertEqual(extract_mod.detect_shader_type(gem_parsed), "liltoon")
        gem_spec, _, gem_warnings = extract_mod.convert_mat_to_ue5_spec(gem_parsed, "MI_LilGem")
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_LilGem", gem_spec)), [])
        self.assertEqual(gem_spec["master"], "visor")
        self.assertAlmostEqual(gem_spec["scalars"]["OpacityVal"], 0.62, places=4)
        self.assertAlmostEqual(gem_spec["scalars"]["MatCapAddToLight"], 0.75, places=4)
        self.assertTrue(any("Refraction/Gem" in w for w in gem_warnings))

        fur_parsed = extract_mod.parse_unity_mat_yaml(LILTOON_UNLIT_FUR_MAT)
        self.assertEqual(extract_mod.detect_shader_type(fur_parsed), "liltoon")
        fur_spec, _, fur_warnings = extract_mod.convert_mat_to_ue5_spec(fur_parsed, "MI_LilFurFlat")
        self.assertEqual(fur_spec["scalars"]["ShadingMode"], 5.0)
        self.assertTrue(any("Fur" in w for w in fur_warnings))

    def test_uts_outline_mm_to_cm_and_properties(self) -> None:
        parsed = extract_mod.parse_unity_mat_yaml(UTS_FULL_MAT)
        self.assertEqual(extract_mod.detect_shader_type(parsed), "uts")
        spec, outline, warnings = extract_mod.convert_mat_to_ue5_spec(parsed, "MI_UTSJacket")

        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_UTSJacket", spec)), [])
        self.assertEqual(spec["scalars"]["ShadingMode"], 1.0)
        self.assertAlmostEqual(spec["scalars"]["ShadowBorder"], 0.55, places=4)
        self.assertAlmostEqual(spec["scalars"]["ShadowBlur"], 0.04, places=4)
        self.assertAlmostEqual(spec["scalars"]["Shadow2ndStrength"], 1.0, places=4)
        self.assertAlmostEqual(spec["scalars"]["Shadow2ndBorder"], 0.2, places=4)
        self.assertAlmostEqual(spec["scalars"]["RimWidth"], 0.65, places=4)
        self.assertAlmostEqual(spec["scalars"]["RimSharpness"], 1.0, places=4)
        self.assertAlmostEqual(spec["scalars"]["MatCapMultiply"], 1.0, places=4)
        self.assertAlmostEqual(spec["scalars"]["EmissionStrength"], 1.0, places=4)
        # Critical mm -> cm conversion: 2.5 mm * 0.1 = 0.25 cm
        self.assertIsNotNone(outline)
        assert outline is not None
        self.assertAlmostEqual(outline["width"], 0.25, places=5)
        self.assertAlmostEqual(outline["tint_mix"], 1.0, places=4)
        # Antipodean Rim mapped natively to AntiRimStrength / AntiRimColor
        self.assertAlmostEqual(spec["scalars"]["AntiRimStrength"], 1.0, places=4)
        self.assertIn("AntiRimColor", spec["vectors"])
        # Warnings for _1st_ShadeMap, _Set_1st_ShadePosition MRO, and _NormalMap flip (no Antipodean warning!)
        self.assertTrue(any("_1st_ShadeMap" in w for w in warnings))
        self.assertFalse(any("Antipodean" in w for w in warnings))
        self.assertTrue(any("_Set_1st_ShadePosition" in w and "pack_mro.py" in w for w in warnings))
        self.assertTrue(any("_NormalMap" in w and "DirectX" in w for w in warnings))

    def test_scss_lightramp_swapped_fresnel_and_clipspace_warning(self) -> None:
        parsed = extract_mod.parse_unity_mat_yaml(SCSS_LIGHTRAMP_MAT)
        self.assertEqual(extract_mod.detect_shader_type(parsed), "scss")
        spec, outline, warnings = extract_mod.convert_mat_to_ue5_spec(parsed, "MI_SCSSCloak")

        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_SCSSCloak", spec)), [])
        self.assertEqual(spec["scalars"]["ShadingMode"], 0.0)
        self.assertIn("RampTex", spec["textures"])
        self.assertAlmostEqual(spec["scalars"]["RampOffset"], 0.08, places=4)
        self.assertAlmostEqual(spec["scalars"]["ShadowStrength"], 0.65, places=4)
        # SCSS swapped labels: _FresnelWidth=0.55 -> RimStrength=0.55; _FresnelStrength=0.3 -> RimSharpness=0.7
        self.assertAlmostEqual(spec["scalars"]["RimStrength"], 0.55, places=4)
        self.assertAlmostEqual(spec["scalars"]["RimSharpness"], 0.7, places=4)
        self.assertAlmostEqual(spec["scalars"]["RimLightMask"], 0.0, places=4)
        # _Matcap1Blend=1 (Multiply) * 0.5
        self.assertAlmostEqual(spec["scalars"]["MatCapMultiply"], 0.5, places=4)
        # Outline mode 2 = Colored (tint_mix = 0.0), width = 0.24 cm
        self.assertIsNotNone(outline)
        assert outline is not None
        self.assertAlmostEqual(outline["width"], 0.24, places=5)
        self.assertAlmostEqual(outline["tint_mix"], 0.0, places=4)
        # Warnings
        self.assertTrue(any("ClipSpace" in w for w in warnings))
        self.assertTrue(any("_Matcap2" in w for w in warnings))
        self.assertTrue(any("AudioLink" in w for w in warnings))
        self.assertTrue(any("_ShadowMask" in w and "UseMRO = 1.0" in w for w in warnings))

    def test_mochie_uber_and_mochie_standard_roughness_and_packed_map(self) -> None:
        uber_parsed = extract_mod.parse_unity_mat_yaml(MOCHIE_UBER_MAT)
        self.assertEqual(extract_mod.detect_shader_type(uber_parsed), "mochie")
        u_spec, u_ol, u_warn = extract_mod.convert_mat_to_ue5_spec(uber_parsed, "MI_MochieJacket")

        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_MochieJacket", u_spec)), [])
        self.assertEqual(u_spec["scalars"]["ShadingMode"], 1.0)
        self.assertAlmostEqual(u_spec["scalars"]["ShadowBorder"], 0.55, places=4)
        self.assertAlmostEqual(u_spec["scalars"]["ShadowBlur"], 0.15, places=4)
        # Critical: Mochie Uber _Glossiness=0.25 IS Roughness directly when _UseSmoothMap=0
        self.assertAlmostEqual(u_spec["scalars"]["RoughnessValue"], 0.25, places=4)
        self.assertAlmostEqual(u_spec["scalars"]["RimSharpness"], 0.7, places=4)
        self.assertAlmostEqual(u_spec["scalars"]["MatCapReplace"], 0.45, places=4)
        self.assertAlmostEqual(u_spec["scalars"]["EmissionStrength"], 1.5, places=4)
        # Outline width = _OutlineThicc (0.15) * _OutlineMult (2.0) = 0.30 cm
        self.assertIsNotNone(u_ol)
        assert u_ol is not None
        self.assertAlmostEqual(u_ol["width"], 0.30, places=5)
        self.assertAlmostEqual(u_ol["tint_mix"], 1.0, places=4)
        self.assertAlmostEqual(u_ol["emission"], 1.0, places=4)
        self.assertTrue(any("AudioLink" in w for w in u_warn))

        std_parsed = extract_mod.parse_unity_mat_yaml(MOCHIE_STANDARD_MAT)
        self.assertEqual(extract_mod.detect_shader_type(std_parsed), "mochie")
        s_spec, s_ol, s_warn = extract_mod.convert_mat_to_ue5_spec(std_parsed, "MI_MochieMetal")

        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_MochieMetal", s_spec)), [])
        self.assertIsNone(s_ol)
        self.assertEqual(s_spec["scalars"]["ShadingMode"], 6.0)
        self.assertEqual(s_spec["scalars"]["PBRMix"], 1.0)
        self.assertAlmostEqual(s_spec["scalars"]["MetallicValue"], 0.92, places=4)
        # _SmoothnessToggle=1 -> Roughness = abs(1 - 0.78) = 0.22
        self.assertAlmostEqual(s_spec["scalars"]["RoughnessValue"], 0.22, places=4)
        self.assertTrue(any("_PackedMap" in w and "swap R<->B" in w for w in s_warn))
        self.assertTrue(any("_NormalMap" in w and "--flip-normal-y" in w for w in s_warn))

    def test_urp_lit_opaque_and_transparent_visor(self) -> None:
        glass_parsed = extract_mod.parse_unity_mat_yaml(URP_LIT_GLASS_MAT)
        self.assertEqual(extract_mod.detect_shader_type(glass_parsed), "standard")
        g_spec, g_ol, _ = extract_mod.convert_mat_to_ue5_spec(glass_parsed, "MI_URPGlass")
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_URPGlass", g_spec)), [])
        self.assertIsNone(g_ol)
        self.assertEqual(g_spec["master"], "visor")
        self.assertAlmostEqual(g_spec["scalars"]["OpacityVal"], 0.45, places=4)
        self.assertAlmostEqual(g_spec["scalars"]["MatCapAddToLight"], 0.0, places=4)
        self.assertAlmostEqual(g_spec["scalars"]["FresnelRimStrength"], 0.25, places=4)

        metal_parsed = extract_mod.parse_unity_mat_yaml(URP_LIT_OPAQUE_MAT)
        self.assertEqual(extract_mod.detect_shader_type(metal_parsed), "standard")
        m_spec, _, m_warn = extract_mod.convert_mat_to_ue5_spec(metal_parsed, "MI_URPMetal")
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_URPMetal", m_spec)), [])
        self.assertEqual(m_spec["scalars"]["ShadingMode"], 6.0)
        self.assertEqual(m_spec["scalars"]["PBRMix"], 1.0)
        self.assertAlmostEqual(m_spec["scalars"]["RoughnessValue"], 0.35, places=4)
        self.assertAlmostEqual(m_spec["scalars"]["EmissionStrength"], 2.5, places=4)
        self.assertTrue(any("Specular workflow" in w for w in m_warn))
        self.assertTrue(any("Albedo Alpha" in w for w in m_warn))
        self.assertTrue(any("_OcclusionMap" in w and "UseMRO = 1.0" in w for w in m_warn))

    def test_xstoon_and_arktoon_lightweight_auto_detection(self) -> None:
        xs_parsed = extract_mod.parse_unity_mat_yaml(XSTOON_MAT)
        self.assertEqual(extract_mod.detect_shader_type(xs_parsed), "xstoon")
        xs_spec, xs_ol, _ = extract_mod.convert_mat_to_ue5_spec(xs_parsed, "MI_XS")
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_XS", xs_spec)), [])
        self.assertEqual(xs_spec["scalars"]["ShadingMode"], 1.0)
        self.assertAlmostEqual(xs_spec["scalars"]["ShadowBlur"], 0.2, places=4)
        self.assertIsNotNone(xs_ol)
        assert xs_ol is not None
        self.assertAlmostEqual(xs_ol["width"], 0.16, places=5)

        ark_parsed = extract_mod.parse_unity_mat_yaml(ARKTOON_MAT)
        self.assertEqual(extract_mod.detect_shader_type(ark_parsed), "arktoon")
        ark_spec, ark_ol, _ = extract_mod.convert_mat_to_ue5_spec(ark_parsed, "MI_Ark")
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_Ark", ark_spec)), [])
        self.assertAlmostEqual(ark_spec["scalars"]["ShadowBorder"], 0.42, places=4)
        self.assertIsNotNone(ark_ol)
        assert ark_ol is not None
        self.assertAlmostEqual(ark_ol["tint_mix"], 0.6, places=4)

    def test_crlf_line_endings_parse_cleanly(self) -> None:
        crlf_text = MOCHIE_UBER_MAT.replace("\n", "\r\n")
        parsed = extract_mod.parse_unity_mat_yaml(crlf_text)
        self.assertEqual(parsed["name"], "MochieJacket")
        self.assertIn("_MainTex", parsed["textures"])
        self.assertIn("_BumpMap", parsed["textures"])
        self.assertEqual(extract_mod.detect_shader_type(parsed), "mochie")


class TestSampleUnityMatsAndCLIOverrides(unittest.TestCase):
    def test_all_seven_sample_fixtures_exist_and_convert_end_to_end(self) -> None:
        expected_files = [
            "PoiyomiBody.mat",
            "LilToonHair.mat",
            "LilToonLashesCutout.mat",
            "UTSCloth.mat",
            "SCSSArmor.mat",
            "StandardPBR.mat",
            "VisorGlass.mat",
        ]
        mat_paths = [SAMPLE_MATS_DIR / f for f in expected_files]
        for p in mat_paths:
            self.assertTrue(p.is_file(), f"Missing sample fixture: {p}")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            preset_out = root / "preset_all.json"
            outline_out = root / "outline_all.json"
            rc = extract_mod.main(
                [
                    *[str(p) for p in mat_paths],
                    "--shader",
                    "auto",
                    "--output",
                    str(preset_out),
                    "--outline-output",
                    str(outline_out),
                    "--prefix",
                    "MI_Sample_",
                ]
            )
            self.assertEqual(rc, 0)

            preset = json.loads(preset_out.read_text(encoding="utf-8"))
            outline = json.loads(outline_out.read_text(encoding="utf-8"))

            # Cross-validate against UE5 build_materials (schema + --dry-run) and Blender outline validator
            self.assertEqual(ue5_mod.validate_preset(preset), [])
            self.assertEqual(ue5_mod.main(["--config", str(preset_out), "--dry-run"]), 0)
            self.assertEqual(blender_mod.validate_config(outline), [])
            self.assertEqual(preset["masters"]["masked"], "M_CrossShade_Masked")

            # Check exact auto-detection per sample fixture
            self.assertEqual(
                preset["detected_shaders"],
                {
                    "MI_Sample_PoiyomiBody": "poiyomi",
                    "MI_Sample_LilToonHair": "liltoon",
                    "MI_Sample_LilToonLashesCutout": "liltoon",
                    "MI_Sample_UTSCloth": "uts",
                    "MI_Sample_SCSSArmor": "scss",
                    "MI_Sample_StandardPBR": "standard",
                    "MI_Sample_VisorGlass": "poiyomi",
                },
            )

            mats = preset["materials"]
            self.assertEqual(mats["MI_Sample_PoiyomiBody"]["master"], "surface")
            self.assertEqual(mats["MI_Sample_PoiyomiBody"]["scalars"]["ShadingMode"], 1.0)
            self.assertAlmostEqual(mats["MI_Sample_PoiyomiBody"]["scalars"]["RimSharpness"], 0.65, places=4)
            self.assertEqual(mats["MI_Sample_LilToonHair"]["master"], "surface")
            self.assertEqual(mats["MI_Sample_LilToonHair"]["scalars"]["ShadingMode"], 1.0)
            self.assertAlmostEqual(mats["MI_Sample_LilToonHair"]["scalars"]["AOShiftMin"], 0.25, places=4)
            self.assertAlmostEqual(mats["MI_Sample_LilToonHair"]["scalars"]["AOShiftMax"], 0.75, places=4)
            self.assertGreater(mats["MI_Sample_LilToonHair"]["vectors"]["ShadowBorderColor"][0], 0.7)
            self.assertEqual(mats["MI_Sample_LilToonLashesCutout"]["master"], "masked")
            self.assertEqual(mats["MI_Sample_LilToonLashesCutout"]["scalars"]["ShadingMode"], 1.0)
            self.assertAlmostEqual(mats["MI_Sample_LilToonLashesCutout"]["scalars"]["AlphaCutoff"], 0.4, places=4)
            self.assertEqual(mats["MI_Sample_UTSCloth"]["master"], "surface")
            self.assertEqual(mats["MI_Sample_UTSCloth"]["scalars"]["ShadingMode"], 1.0)
            self.assertEqual(mats["MI_Sample_SCSSArmor"]["master"], "surface")
            self.assertEqual(mats["MI_Sample_SCSSArmor"]["scalars"]["ShadingMode"], 1.0)
            self.assertAlmostEqual(mats["MI_Sample_SCSSArmor"]["scalars"]["RimStrength"], 0.45, places=4)
            self.assertAlmostEqual(mats["MI_Sample_SCSSArmor"]["scalars"]["RimSharpness"], 0.75, places=4)
            self.assertEqual(mats["MI_Sample_StandardPBR"]["master"], "surface")
            self.assertEqual(mats["MI_Sample_StandardPBR"]["scalars"]["ShadingMode"], 6.0)
            self.assertEqual(mats["MI_Sample_StandardPBR"]["scalars"]["PBRMix"], 1.0)
            self.assertAlmostEqual(mats["MI_Sample_StandardPBR"]["scalars"]["RoughnessValue"], 0.2, places=4)
            self.assertEqual(mats["MI_Sample_VisorGlass"]["master"], "visor")
            self.assertAlmostEqual(mats["MI_Sample_VisorGlass"]["scalars"]["OpacityVal"], 0.72, places=4)

            # Check outline slots & cm conversions (UTS 1.6mm -> 0.16cm; cutout lashes excluded)
            slots = outline["slots"]
            self.assertEqual(
                set(slots.keys()),
                {
                    "MI_Sample_PoiyomiBody",
                    "MI_Sample_LilToonHair",
                    "MI_Sample_UTSCloth",
                    "MI_Sample_SCSSArmor",
                },
            )
            self.assertAlmostEqual(slots["MI_Sample_PoiyomiBody"]["width"], 0.22, places=5)
            self.assertAlmostEqual(slots["MI_Sample_LilToonHair"]["width"], 0.14, places=5)
            self.assertAlmostEqual(slots["MI_Sample_UTSCloth"]["width"], 0.16, places=5)
            self.assertAlmostEqual(slots["MI_Sample_SCSSArmor"]["width"], 0.18, places=5)
            self.assertIn("MI_Sample_Outline", mats)

            # Verify both MRO and OpenGL->DirectX normal warnings are emitted
            warnings = preset.get("conversion_warnings", [])
            self.assertTrue(any("_ShadowBorderMask" in w and "pack_mro.py" in w for w in warnings))
            self.assertTrue(any("_ShadowMask" in w and "UseMRO = 1.0" in w for w in warnings))
            self.assertTrue(any("_MetallicGlossMap" in w and "_OcclusionMap" in w for w in warnings))
            self.assertTrue(any("_BumpMap" in w and "--flip-normal-y" in w for w in warnings))
            self.assertTrue(any("_NormalMap" in w and "flip_green_channel" in w for w in warnings))

    def test_explicit_shader_cli_override_for_every_supported_choice(self) -> None:
        fixture_map = {
            "poiyomi": SAMPLE_MATS_DIR / "PoiyomiBody.mat",
            "liltoon": SAMPLE_MATS_DIR / "LilToonHair.mat",
            "uts": SAMPLE_MATS_DIR / "UTSCloth.mat",
            "scss": SAMPLE_MATS_DIR / "SCSSArmor.mat",
            "standard": SAMPLE_MATS_DIR / "StandardPBR.mat",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Test forcing --shader standard on PoiyomiBody.mat overrides auto-detection
            forced_out = root / "forced_standard.json"
            forced_ol = root / "forced_standard_ol.json"
            rc = extract_mod.main(
                [
                    str(SAMPLE_MATS_DIR / "PoiyomiBody.mat"),
                    "--shader",
                    "standard",
                    "--output",
                    str(forced_out),
                    "--outline-output",
                    str(forced_ol),
                ]
            )
            self.assertEqual(rc, 0)
            forced_preset = json.loads(forced_out.read_text(encoding="utf-8"))
            forced_outline = json.loads(forced_ol.read_text(encoding="utf-8"))
            self.assertEqual(ue5_mod.validate_preset(forced_preset), [])
            self.assertEqual(blender_mod.validate_config(forced_outline), [])
            self.assertEqual(forced_preset["detected_shaders"]["MI_Char_PoiyomiBody"], "standard")
            self.assertEqual(forced_preset["materials"]["MI_Char_PoiyomiBody"]["scalars"]["ShadingMode"], 6.0)
            self.assertEqual(forced_outline["slots"], {})

            # Test every explicit --shader choice including mochie
            mochie_file = root / "MochieSample.mat"
            mochie_file.write_text(MOCHIE_UBER_MAT, encoding="utf-8")
            fixture_map["mochie"] = mochie_file

            for shader_flag, mat_path in fixture_map.items():
                out_json = root / f"out_{shader_flag}.json"
                ol_json = root / f"ol_{shader_flag}.json"
                rc = extract_mod.main(
                    [
                        str(mat_path),
                        "--shader",
                        shader_flag,
                        "--output",
                        str(out_json),
                        "--outline-output",
                        str(ol_json),
                    ]
                )
                self.assertEqual(rc, 0, f"CLI failed for --shader {shader_flag}")
                preset = json.loads(out_json.read_text(encoding="utf-8"))
                outline = json.loads(ol_json.read_text(encoding="utf-8"))
                self.assertEqual(ue5_mod.validate_preset(preset), [], f"UE5 validation failed for {shader_flag}")
                self.assertEqual(blender_mod.validate_config(outline), [], f"Blender validation failed for {shader_flag}")
                self.assertEqual(list(preset["detected_shaders"].values()), [shader_flag])

    def test_cli_glob_expansion_and_shader_path_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            preset_out = root / "glob_preset.json"
            rc = extract_mod.main(
                [
                    str(SAMPLE_MATS_DIR / "*.mat"),
                    "--output",
                    str(preset_out),
                ]
            )
            self.assertEqual(rc, 0)
            preset = json.loads(preset_out.read_text(encoding="utf-8"))
            self.assertEqual(ue5_mod.validate_preset(preset), [])
            self.assertEqual(len(preset["detected_shaders"]), 7)
            self.assertEqual(preset["materials"]["MI_Char_LilToonLashesCutout"]["master"], "masked")
            self.assertAlmostEqual(
                preset["materials"]["MI_Char_LilToonLashesCutout"]["scalars"]["AlphaCutoff"], 0.4, places=4
            )

            # Test --unity-project shader .meta path resolution for every family
            shaders_dir = root / "Assets" / "Shaders"
            shaders_dir.mkdir(parents=True)
            shader_cases = {
                "11111111111111111111111111111101": ("PoiyomiToon10.shader", "poiyomi"),
                "11111111111111111111111111111102": ("lilToon/lts.shader", "liltoon"),
                "11111111111111111111111111111103": ("UnityChanToonShader/Toon_DoubleShadeWithFeather.shader", "uts"),
                "11111111111111111111111111111104": ("SCSS/Crosstone.shader", "scss"),
                "11111111111111111111111111111105": ("Mochie/MochieUber.shader", "mochie"),
                "11111111111111111111111111111106": ("URP/Lit.shader", "standard"),
                "11111111111111111111111111111107": ("Xiexe/XSToon.shader", "xstoon"),
                "11111111111111111111111111111108": ("Arktoon/ArktoonOpaque.shader", "arktoon"),
            }
            for guid, (rel_shader, _) in shader_cases.items():
                sp = shaders_dir / rel_shader
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text("// synthetic shader placeholder\n", encoding="utf-8")
                Path(f"{sp}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")

            gmap = extract_mod.build_guid_map(root)
            for guid, (_, expected_family) in shader_cases.items():
                minimal_mat = f"""%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: TestMat
  m_Shader: {{fileID: 4800000, guid: {guid}, type: 3}}
  m_SavedProperties:
    m_Floats: []
    m_Colors: []
"""
                parsed = extract_mod.parse_unity_mat_yaml(minimal_mat, guid_map=gmap)
                self.assertEqual(extract_mod.detect_shader_type(parsed), expected_family)

    def test_additional_shader_branches_and_error_handling(self) -> None:
        # Mochie Uber: TextureRamp (_ShadowMode=1) + _UseSmoothMap=1 (inverted)
        mochie_ramp = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: MochieRamp
  m_SavedProperties:
    m_TexEnvs:
    - _ShadowRamp:
        m_Texture: {fileID: 2800000, guid: 77777777777777777777777777777701, type: 3}
    m_Floats:
    - _RenderMode: 1
    - _ShadowToggle: 1
    - _ShadowMode: 1
    - _RampPos: 0.12
    - _Glossiness: 0.8
    - _UseSmoothMap: 1
"""
        p_mr = extract_mod.parse_unity_mat_yaml(mochie_ramp)
        s_mr, _, _ = extract_mod.convert_mat_to_ue5_spec(p_mr, "MI_MR")
        self.assertEqual(s_mr["scalars"]["ShadingMode"], 0.0)
        self.assertIn("RampTex", s_mr["textures"])
        self.assertAlmostEqual(s_mr["scalars"]["RoughnessValue"], 0.2, places=4)
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_MR", s_mr)), [])

        # lilToon Lite (_MatCapMul=1 -> Multiply)
        lil_lite = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: LilLite
  m_Shader: {fileID: 4800000, guid: 381af8ba8e1740a41b9768ccfb0416c2, type: 3}
  m_SavedProperties:
    m_TexEnvs:
    - _MatCapTex:
        m_Texture: {fileID: 2800000, guid: 77777777777777777777777777777702, type: 3}
    m_Ints:
    - _UseMatCap: 1
    - _MatCapMul: 1
    m_Floats:
    - _MatCapBlend: 0.6
"""
        p_ll = extract_mod.parse_unity_mat_yaml(lil_lite)
        self.assertEqual(extract_mod.detect_shader_type(p_ll), "liltoon")
        s_ll, _, _ = extract_mod.convert_mat_to_ue5_spec(p_ll, "MI_LL")
        self.assertAlmostEqual(s_ll["scalars"]["MatCapMultiply"], 0.6, places=4)
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_LL", s_ll)), [])

        # UTS TransClipping -> Visor with _Tweak_transparency
        uts_trans = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: UTSGlass
  m_SavedProperties:
    m_Ints:
    - _TransparentEnabled: 1
    m_Floats:
    - _Tweak_transparency: -0.25
    m_Colors:
    - _BaseColor: {r: 0.9, g: 0.95, b: 1.0, a: 0.8}
"""
        p_ut = extract_mod.parse_unity_mat_yaml(uts_trans)
        self.assertEqual(extract_mod.detect_shader_type(p_ut), "uts")
        s_ut, _, _ = extract_mod.convert_mat_to_ue5_spec(p_ut, "MI_UT")
        self.assertEqual(s_ut["master"], "visor")
        self.assertAlmostEqual(s_ut["scalars"]["OpacityVal"], 0.55, places=4)
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_UT", s_ut)), [])

        # Invalid shader_type raises ValueError
        with self.assertRaises(ValueError):
            extract_mod.convert_mat_to_ue5_spec(p_ut, "MI_UT", shader_type="unknown_shader")


class TestCutoutAndTwoSidedMaskedRouting(unittest.TestCase):
    def _assert_masked(
        self,
        yaml_text: str,
        expected_shader: str,
        expected_cutoff: float,
        mi_name: str = "MI_TestMasked",
        expect_outline: bool = False,
    ) -> Dict[str, Any]:
        parsed = extract_mod.parse_unity_mat_yaml(yaml_text)
        self.assertEqual(extract_mod.detect_shader_type(parsed), expected_shader)
        spec, outline, _ = extract_mod.convert_mat_to_ue5_spec(parsed, mi_name)
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset(mi_name, spec)), [])
        self.assertEqual(spec["master"], "masked")
        self.assertAlmostEqual(spec["scalars"]["AlphaCutoff"], expected_cutoff, places=4)
        if expect_outline:
            self.assertIsNotNone(outline)
        else:
            self.assertIsNone(outline)
        return spec

    def test_cutout_routing_across_all_shader_families(self) -> None:
        # 1. Poiyomi Cutout (_Mode == 1 + _Cutoff)
        poi_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: PoiLashes
  m_ValidKeywords:
  - _ALPHATEST_ON
  stringTagMap:
    RenderType: TransparentCutout
  m_SavedProperties:
    m_Floats:
    - _Mode: 1
    - _LightingMode: 1
    - _Cutoff: 0.45
"""
        self._assert_masked(poi_cutout, "poiyomi", 0.45)

        # 2. lilToon Cutout via official lts_cutout_o GUID (cutout + outline both enabled!)
        lil_cutout_o = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: LilHairCard
  m_Shader: {fileID: 4800000, guid: 3b4aa19949601f046a20ca8bdaee929f, type: 3}
  m_SavedProperties:
    m_Ints:
    - _UseOutline: 0
    - _UseShadow: 1
    m_Floats:
    - _Cutoff: 0.35
    - _OutlineWidth: 0.1
"""
        self._assert_masked(lil_cutout_o, "liltoon", 0.35, expect_outline=True)

        # 3. UTS2/UTS3 Cutout (_ClippingMode == 1, _Clipping_Level)
        uts_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: UTSBangs
  m_SavedProperties:
    m_Floats:
    - _BaseColor_Step: 0.5
    - _ClippingMode: 1
    - _Clipping_Level: 0.38
"""
        self._assert_masked(uts_cutout, "uts", 0.38)

        # 4. SCSS Cutout (RenderType: TransparentCutout + _ALPHATEST_ON)
        scss_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: SCSSFeather
  m_ValidKeywords:
  - _ALPHATEST_ON
  stringTagMap:
    RenderType: TransparentCutout
  m_SavedProperties:
    m_Floats:
    - _CrosstoneToneSeparation: 0.5
    - _Cutoff: 0.3
"""
        self._assert_masked(scss_cutout, "scss", 0.3)

        # 5. Mochie Uber Cutout (_BlendMode == 1) & Mochie Standard Cutout (_BlendMode == 1)
        mochie_uber_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: MochieLace
  m_SavedProperties:
    m_Floats:
    - _BlendMode: 1
    - _ShadowToggle: 1
    - _Cutoff: 0.42
"""
        self._assert_masked(mochie_uber_cutout, "mochie", 0.42)

        mochie_std_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: MochieStdGrate
  m_SavedProperties:
    m_Floats:
    - _BlendMode: 1
    - _PrimaryWorkflow: 0
    - _Cutoff: 0.6
"""
        self._assert_masked(mochie_std_cutout, "mochie", 0.6)

        # 6. Unity Built-in Standard Cutout (_Mode == 1) & URP Lit Cutout (_AlphaClip == 1)
        std_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: StdFoliage
  m_Shader: {fileID: 46, guid: 0000000000000000f000000000000000, type: 0}
  m_SavedProperties:
    m_Floats:
    - _Mode: 1
    - _Cutoff: 0.55
"""
        self._assert_masked(std_cutout, "standard", 0.55)

        urp_cutout = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: URPLeaf
  m_Shader: {fileID: 4800000, guid: 933532a4fcc9baf4fa0491de14d08ed7, type: 3}
  m_SavedProperties:
    m_Floats:
    - _Surface: 0
    - _AlphaClip: 1
    - _Cutoff: 0.48
"""
        self._assert_masked(urp_cutout, "standard", 0.48)

    def test_two_sided_opaque_cull_zero_routes_to_masked_with_zero_cutoff(self) -> None:
        # Poiyomi two-sided flat cape (_Cull == 0, opaque _Mode == 0)
        poi_cape = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: PoiCape
  m_SavedProperties:
    m_Ints:
    - _LightingMode: 5
    - _Cull: 0
    m_Floats:
    - _Mode: 0
"""
        cape_spec = self._assert_masked(poi_cape, "poiyomi", 0.0)
        self.assertEqual(cape_spec["scalars"]["ShadingMode"], 5.0)

        # lilToon two-sided opaque ribbon (_Cull == 0)
        lil_ribbon = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: LilRibbon
  m_SavedProperties:
    m_Ints:
    - _lilToonVersion: 40
    - _TransparentMode: 0
    - _UseShadow: 1
    - _Cull: 0
"""
        self._assert_masked(lil_ribbon, "liltoon", 0.0)

        # UTS two-sided opaque cloth (_CullMode == 0)
        uts_cape = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: UTSCape
  m_SavedProperties:
    m_Ints:
    - _ClippingMode: 0
    - _CullMode: 0
    m_Floats:
    - _BaseColor_Step: 0.5
"""
        self._assert_masked(uts_cape, "uts", 0.0)

        # Standard / URP Lit two-sided opaque (_Cull == 0) vs backface-culled (_Cull == 2)
        urp_twosided = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: URPBanner
  m_Shader: {fileID: 4800000, guid: 933532a4fcc9baf4fa0491de14d08ed7, type: 3}
  m_SavedProperties:
    m_Floats:
    - _Surface: 0
    - _AlphaClip: 0
    - _Cull: 0
"""
        self._assert_masked(urp_twosided, "standard", 0.0)

        urp_backface = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: URPSolid
  m_Shader: {fileID: 4800000, guid: 933532a4fcc9baf4fa0491de14d08ed7, type: 3}
  m_SavedProperties:
    m_Floats:
    - _Surface: 0
    - _AlphaClip: 0
    - _Cull: 2
"""
        parsed_bf = extract_mod.parse_unity_mat_yaml(urp_backface)
        spec_bf, _, _ = extract_mod.convert_mat_to_ue5_spec(parsed_bf, "MI_URPSolid")
        self.assertEqual(ue5_mod.validate_preset(_wrap_single_preset("MI_URPSolid", spec_bf)), [])
        self.assertEqual(spec_bf["master"], "surface")
        self.assertNotIn("AlphaCutoff", spec_bf["scalars"])

    def test_japanese_non_ascii_and_duplicate_mat_names_do_not_collide(self) -> None:
        # Pure ASCII stays clean and unchanged
        self.assertEqual(extract_mod.sanitize_asset_name("Hero_Body"), "Hero_Body")
        self.assertEqual(extract_mod.sanitize_asset_name("Char Cloth.01"), "Char_Cloth_01")

        # Distinct Japanese names must NOT collapse to the same "Material" identifier
        n_face = extract_mod.sanitize_asset_name("顔")
        n_hair = extract_mod.sanitize_asset_name("髪")
        n_cloth = extract_mod.sanitize_asset_name("服")
        self.assertEqual(len({n_face, n_hair, n_cloth}), 3)
        for name in (n_face, n_hair, n_cloth):
            self.assertRegex(name, r"^[A-Za-z0-9_]+$")
        # Mixed Japanese + ASCII textures also remain distinct
        self.assertNotEqual(
            extract_mod.sanitize_asset_name("顔_Albedo"),
            extract_mod.sanitize_asset_name("髪_Albedo"),
        )

        # End-to-end convert_mat_files on 3 Japanese lilToon .mat files + duplicate ASCII names
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            jp_paths = []
            for label in ("顔", "髪", "服"):
                p = tdir / f"{label}.mat"
                p.write_text(
                    f"""%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: {label}
  m_SavedProperties:
    m_Ints:
    - _lilToonVersion: 40
    - _UseShadow: 1
""",
                    encoding="utf-8",
                )
                jp_paths.append(p)

            sub_a = tdir / "a"
            sub_b = tdir / "b"
            sub_a.mkdir()
            sub_b.mkdir()
            dup_a = sub_a / "Body.mat"
            dup_b = sub_b / "Body.mat"
            body_yaml = """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: Body
  m_SavedProperties:
    m_Ints:
    - _lilToonVersion: 40
    - _UseShadow: 1
"""
            dup_a.write_text(body_yaml, encoding="utf-8")
            dup_b.write_text(body_yaml, encoding="utf-8")

            preset, _outline = extract_mod.build_presets_from_mat_files(
                jp_paths + [dup_a, dup_b],
                material_dir="/Game/Characters/BoothHero/Materials",
                texture_dir="/Game/Characters/BoothHero/Textures",
                prefix="MI_JP_",
                shader_type="auto",
            )
            self.assertEqual(ue5_mod.validate_preset(preset), [])
            self.assertEqual(len(preset["materials"]), 5)
            self.assertIn("MI_JP_Body", preset["materials"])
            self.assertIn("MI_JP_Body_2", preset["materials"])
            for mi_name in preset["materials"]:
                self.assertRegex(mi_name, r"^[A-Za-z0-9_]+$")
            warnings = preset.get("conversion_warnings", [])
            self.assertTrue(any("顔" in w for w in warnings))
            self.assertTrue(any("duplicate sanitized material name" in w for w in warnings))

    def test_auto_pack_mro_normal_flip_per_slot_outlines_and_cloth_mode(self) -> None:
        pack_mod = _load_module("pack_mro_for_extract_test", "tools/pack_mro.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tex_dir = root / "Assets" / "Textures"
            tex_dir.mkdir(parents=True)
            pack_out_dir = root / "packed_mro"

            # Create real 2x2 PNGs via stdlib pack_mro writer:
            # 1) Mochie _PackedMap: R=AO(200), G=Roughness(80), B=Metallic(220)
            mochie_packed = tex_dir / "Mochie_Packed.png"
            pack_mod.write_png_stdlib(
                mochie_packed, 2, 2, bytes([200, 80, 220]) * 4, color_type=pack_mod.COLOR_TYPE_RGB
            )
            (tex_dir / "Mochie_Packed.png.meta").write_text(
                "fileFormatVersion: 2\nguid: 10101010101010101010101010101010\n", encoding="utf-8"
            )
            # 2) Normal map PNG
            norm_png = tex_dir / "Shared_Normal.png"
            pack_mod.write_png_stdlib(
                norm_png, 2, 2, bytes([128, 200, 255]) * 4, color_type=pack_mod.COLOR_TYPE_RGB
            )
            (tex_dir / "Shared_Normal.png.meta").write_text(
                "fileFormatVersion: 2\nguid: 20202020202020202020202020202020\n", encoding="utf-8"
            )
            # 3) Unity Standard Albedo with Smoothness=204 (~0.8 -> Roughness=51) in Alpha channel
            albedo_alpha = tex_dir / "Std_AlbedoAlpha.png"
            pack_mod.write_png_stdlib(
                albedo_alpha, 2, 2, bytes([180, 120, 90, 204]) * 4, color_type=pack_mod.COLOR_TYPE_RGBA
            )
            (tex_dir / "Std_AlbedoAlpha.png.meta").write_text(
                "fileFormatVersion: 2\nguid: 30303030303030303030303030303030\n", encoding="utf-8"
            )

            mats_dir = root / "mats"
            mats_dir.mkdir()
            # Material A: Mochie Standard with _PackedMap + normal map
            m_mochie = mats_dir / "MochieArmor.mat"
            m_mochie.write_text(
                """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: MochieArmor
  m_SavedProperties:
    m_TexEnvs:
    - _PackedMap:
        m_Texture: {fileID: 2800000, guid: 10101010101010101010101010101010, type: 3}
    - _NormalMap:
        m_Texture: {fileID: 2800000, guid: 20202020202020202020202020202020, type: 3}
    m_Floats:
    - _PrimaryWorkflow: 1
    - _SmoothnessToggle: 0
""",
                encoding="utf-8",
            )
            # Material B: Unity Standard with Albedo-Alpha Smoothness (_SmoothnessTextureChannel=1)
            m_std = mats_dir / "StdMetal.mat"
            m_std.write_text(
                """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: StdMetal
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 30303030303030303030303030303030, type: 3}
    m_Floats:
    - _Mode: 0
    - _Metallic: 0.75
    - _SmoothnessTextureChannel: 1
""",
                encoding="utf-8",
            )
            # Material C & D: Poiyomi Cloth (Mode 7) + Poiyomi Multilayer with DISTINCT outline colors
            m_cloth = mats_dir / "VelvetCape.mat"
            m_cloth.write_text(
                """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: VelvetCape
  m_ValidKeywords:
  - _OUTLINES
  m_SavedProperties:
    m_TexEnvs:
    - _MainTex:
        m_Texture: {fileID: 2800000, guid: 30303030303030303030303030303030, type: 3}
    m_Ints:
    - _LightingMode: 7
    - _EnableOutlines: 1
    m_Floats:
    - _LineWidth: 0.14
    - _OutlineTintMix: 0.6
    m_Colors:
    - _LineColor: {r: 0.8, g: 0.1, b: 0.1, a: 1}
""",
                encoding="utf-8",
            )
            m_sdf = mats_dir / "AnimeFaceSDF.mat"
            m_sdf.write_text(
                """%YAML 1.1
--- !u!21 &2100000
Material:
  m_Name: AnimeFaceSDF
  m_ValidKeywords:
  - _OUTLINES
  m_SavedProperties:
    m_Ints:
    - _LightingMode: 8
    - _EnableOutlines: 1
    m_Floats:
    - _LineWidth: 0.09
    m_Colors:
    - _LineColor: {r: 0.1, g: 0.1, b: 0.8, a: 1}
""",
                encoding="utf-8",
            )

            preset, outline_cfg = extract_mod.build_presets_from_mat_files(
                [m_mochie, m_std, m_cloth, m_sdf],
                unity_project=root,
                pack_textures_dir=pack_out_dir,
                per_slot_outlines=True,
            )
            self.assertEqual(ue5_mod.validate_preset(preset), [])
            self.assertEqual(blender_mod.validate_config(outline_cfg), [])

            mats = preset["materials"]
            # 1) Mochie _PackedMap R<->B auto-swapped into UE5 MRO (R=220, G=80, B=200)
            self.assertEqual(mats["MI_Char_MochieArmor"]["scalars"]["UseMRO"], 1.0)
            self.assertEqual(mats["MI_Char_MochieArmor"]["textures"]["MRO"], "T_MI_Char_MochieArmor_MRO")
            mochie_mro_img = pack_mod.read_png_stdlib(pack_out_dir / "T_MI_Char_MochieArmor_MRO.png")
            self.assertEqual((mochie_mro_img.rgba[0], mochie_mro_img.rgba[1], mochie_mro_img.rgba[2]), (220, 80, 200))

            # 2) Unity Standard Albedo-Alpha Smoothness auto-extracted (Roughness = 255 - 204 = 51)
            self.assertEqual(mats["MI_Char_StdMetal"]["scalars"]["UseMRO"], 1.0)
            std_mro_img = pack_mod.read_png_stdlib(pack_out_dir / "T_MI_Char_StdMetal_MRO.png")
            self.assertEqual(std_mro_img.rgba[1], 51)
            self.assertEqual(std_mro_img.rgba[2], 255)

            # 3) Poiyomi Cloth (Mode 7) native, SDF (Mode 8) falls back to 1 with warning
            self.assertEqual(mats["MI_Char_VelvetCape"]["scalars"]["ShadingMode"], 7.0)
            self.assertEqual(mats["MI_Char_AnimeFaceSDF"]["scalars"]["ShadingMode"], 1.0)

            # 4) Per-slot outline MIs created with exact colors & Bc bound when tint_mix > 0
            self.assertIn("MI_Char_VelvetCape_Outline", mats)
            self.assertIn("MI_Char_AnimeFaceSDF_Outline", mats)
            self.assertNotIn("MI_Char_Outline", mats)
            self.assertEqual(mats["MI_Char_VelvetCape_Outline"]["textures"]["Bc"], "T_Std_AlbedoAlpha")
            self.assertEqual(outline_cfg["slots"]["MI_Char_VelvetCape"]["outline_material"], "MI_Char_VelvetCape_Outline")
            self.assertEqual(outline_cfg["slots"]["MI_Char_AnimeFaceSDF"]["outline_material"], "MI_Char_AnimeFaceSDF_Outline")

            # 5) Resolved warnings suppressed cleanly (no normal flip, no MRO, no Albedo-Alpha, no multi-outline)
            warnings = preset.get("conversion_warnings", [])
            self.assertFalse(any("Normal map detected" in w for w in warnings))
            self.assertFalse(any("pack into a single linear 8-bit RGB MRO" in w for w in warnings))
            self.assertFalse(any("Smoothness stored in Albedo Alpha" in w for w in warnings))
            self.assertFalse(any("Multiple distinct outline colors" in w for w in warnings))
            self.assertTrue(any("SDF" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
