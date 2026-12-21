#!/usr/bin/env python3
"""Standalone Unity .mat YAML parser -> CrossShade-UE5 JSON preset converter (stdlib only).

Parses Unity serialized `.mat` YAML files without PyYAML or third-party packages, converts
sRGB color properties into linear light via IEC 61966-2-1, resolves `.meta` texture GUIDs
when `--unity-project` is provided, auto-detects the source shader family (or honors
`--shader`), and emits:
  1. A JSON material preset directly consumable by `ue5/build_materials.py`.
  2. Optionally, an outline JSON config directly consumable by `blender/build_inverted_hull_outline.py`.

Supported Unity / VRChat shader families (with automatic Cutout & `_Cull == 0` Two-Sided routing to `M_CrossShade_Masked`):
  - `poiyomi`  : Poiyomi Toon 9.3 / 10.x (TextureRamp, MultilayerMath, Wrapped, Skin, Flat,
                 Realistic, Cloth, Visor/MatCap, Rim 9.3 `_RimSharpness` & 10.0 `_RimBlur`, Outlines)
  - `liltoon`  : lilToon 1.x / 2.x (Opaque, Cutout, Transparent, Lite, Multi, Outline variants,
                 1st/2nd/3rd shadow bands, scale+offset `_ShadowAOShift`, Rim, MatCap, Emission)
  - `uts`      : UTS2 / UTS3 (Unity-Chan Toon Shader / `com.unity.toonshader`, mm->cm outlines,
                 1st/2nd shade steps & feathers, Rim & Antipodean Rim, MatCap, Emission, TransClipping)
  - `scss`     : Silent's Cel Shading Shader (Lightramp / Flat Lit Toon & Crosstone, Rim,
                 MatCap1, Specular PBR, Outlines)
  - `mochie`   : Mochie Uber Shader & Mochie Standard (Roughness/Smoothness workflows, cel ramp/math,
                 Rim, MatCap, PackedMap hints, Outlines)
  - `standard` : Unity Built-in Standard & URP Lit (Metallic/Smoothness PBR, Transparent -> Visor)
  - `auto`     : Auto-detects all families above plus lightweight support for XSToon 3.0 & Arktoon

Usage:
    python tools/extract_unity_mat_preset.py ue5/examples/sample_unity_mats/*.mat \
        --shader auto \
        --output preset_character.json \
        --outline-output outline_config.json \
        --material-dir /Game/Characters/StylizedHero/Materials \
        --texture-dir /Game/Characters/StylizedHero/Textures \
        --prefix MI_Char_
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

SHADER_CLI_CHOICES: Tuple[str, ...] = (
    "auto",
    "poiyomi",
    "liltoon",
    "uts",
    "scss",
    "mochie",
    "standard",
)

SUPPORTED_SHADER_FAMILIES: Set[str] = {
    "poiyomi",
    "liltoon",
    "uts",
    "scss",
    "mochie",
    "standard",
    "xstoon",
    "arktoon",
}

LIGHTING_MODE_NAMES: Dict[int, str] = {
    0: "TextureRamp",
    1: "MultilayerMath",
    2: "Wrapped",
    3: "Skin",
    4: "ShadeMap",
    5: "Flat",
    6: "Realistic",
    7: "Cloth",
    8: "SDF",
}

KEYWORD_TO_LIGHTING_MODE: Dict[str, int] = {
    "_LIGHTINGMODE_TEXTURERAMP": 0,
    "_LIGHTINGMODE_MULTILAYER_MATH": 1,
    "_LIGHTINGMODE_WRAPPED": 2,
    "_LIGHTINGMODE_SKIN": 3,
    "_LIGHTINGMODE_SHADEMAP": 4,
    "_LIGHTINGMODE_FLAT": 5,
    "_LIGHTINGMODE_REALISTIC": 6,
    "_LIGHTINGMODE_CLOTH": 7,
    "_LIGHTINGMODE_SDF": 8,
}

SUPPORTED_SHADING_MODES = {0, 1, 2, 3, 5, 6, 7}

# Official lilToon 1.x / 2.x shader asset GUIDs
LILTOON_OUTLINE_GUIDS: Set[str] = {
    "efa77a80ca0344749b4f19fdd5891cbe",  # lts_o
    "3b4aa19949601f046a20ca8bdaee929f",  # lts_cutout_o
    "3c79b10c7e0b2784aaa4c2f8dd17d55e",  # lts_trans_o
    "583a88005abb81a4ebbce757b4851a0d",  # ltsl_o
    "51b2dee0ab07bd84d914a632279b24e1",  # ltsmulti_o
}

LILTOON_TRANSPARENT_GUIDS: Set[str] = {
    "165365ab7100a044ca85fc8c33548a62",  # lts_trans
    "3c79b10c7e0b2784aaa4c2f8dd17d55e",  # lts_trans_o
    "dce3f3e248acc7b4daeda00daf616b4d",  # lts_ref
    "a8d94439709469942bc7dcc9156ba110",  # lts_gem
}

LILTOON_FUR_GUIDS: Set[str] = {
    "55706696b2bdb5d4d8541b89e17085c8",  # lts_fur
    "544c75f56e9af8048b29a6ace5f52091",  # lts_fur_cutout
    "54bc8b41278802d4a81b27fe402994e2",  # lts_fur_two
}

LILTOON_LITE_GUIDS: Set[str] = {
    "381af8ba8e1740a41b9768ccfb0416c2",  # ltsl
    "583a88005abb81a4ebbce757b4851a0d",  # ltsl_o
}

LILTOON_REFRACTION_GEM_GUIDS: Set[str] = {
    "dce3f3e248acc7b4daeda00daf616b4d",  # lts_ref
    "a8d94439709469942bc7dcc9156ba110",  # lts_gem
}

LILTOON_CUTOUT_GUIDS: Set[str] = {
    "85d6126cae43b6847aff4b13f4adb8ec",  # lts_cutout
    "3b4aa19949601f046a20ca8bdaee929f",  # lts_cutout_o
    "544c75f56e9af8048b29a6ace5f52091",  # lts_fur_cutout
}

LILTOON_ALL_GUIDS: Set[str] = (
    {
        "df12117ecd77c31469c224178886498e",  # lts
        "9294844b15dca184d914a632279b24e1",  # ltsmulti
    }
    | LILTOON_CUTOUT_GUIDS
    | LILTOON_OUTLINE_GUIDS
    | LILTOON_TRANSPARENT_GUIDS
    | LILTOON_FUR_GUIDS
    | LILTOON_LITE_GUIDS
)

URP_LIT_GUIDS: Set[str] = {
    "933532a4fcc9baf4fa0491de14d08ed7",  # Universal Render Pipeline/Lit
    "650dd9526735d5b46b79224bc6e94025",  # Universal Render Pipeline/Simple Lit
}

# MRO-relevant texture slots across all supported shaders (property -> channel hint)
MRO_TEXTURE_HINTS: Dict[str, str] = {
    "_ShadowBorderMask": "pre-step shadow AO -> MRO B",
    "_Shadow2ndBorderMask": "2nd shadow AO mask -> MRO B",
    "_ShadowStrengthMask": "shadow AO mask -> MRO B",
    "_LightingAOMaps": "AO -> MRO B",
    "_AOMap": "AO -> MRO B",
    "_OcclusionMap": "Unity G=AO -> MRO B",
    "_MetallicGlossMap": "Unity R=Metallic, A=Smoothness (invert to Roughness) -> MRO R/G",
    "_MetallicMap": "Metallic -> MRO R",
    "_MetallicMask": "Metallic -> MRO R",
    "_SmoothnessTex": "Smoothness (invert to Roughness) -> MRO G",
    "_SmoothnessMap": "Smoothness (invert to Roughness) -> MRO G",
    "_RoughnessMap": "Roughness -> MRO G",
    "_RoughnessTex": "Roughness -> MRO G",
    "_PackedMap": "Mochie default R=AO, G=Roughness, B=Metallic (swap R<->B for UE5 MRO)",
    "_Set_1st_ShadePosition": "UTS shade position/AO -> MRO B",
    "_Set_2nd_ShadePosition": "UTS 2nd shade position/AO -> MRO B",
    "_ShadowMask": "shadow mask/AO -> MRO B",
    "_SpecGlossMap": "Specular/Smoothness (convert to Metallic/Roughness) -> MRO R/G",
}

NORMAL_TEXTURE_PROPS: Tuple[str, ...] = ("_BumpMap", "_NormalMap")


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def srgb_to_linear(value: float) -> float:
    """Convert a single sRGB channel in [0, inf) to linear light using IEC 61966-2-1."""
    v = float(value)
    if v <= 0.0:
        return 0.0
    if v <= 0.04045:
        return v / 12.92
    return ((v + 0.055) / 1.055) ** 2.4


def linear_to_srgb(value: float) -> float:
    """Convert a single linear channel in [0, inf) to sRGB using IEC 61966-2-1."""
    v = float(value)
    if v <= 0.0:
        return 0.0
    if v <= 0.0031308:
        return v * 12.92
    return 1.055 * (v ** (1.0 / 2.4)) - 0.055


def rgba_srgb_to_linear(color: Dict[str, float]) -> List[float]:
    """Convert a Unity RGBA dict ({r, g, b, a}) from sRGB RGB + linear Alpha to linear [R, G, B, A]."""
    return [
        round(srgb_to_linear(color.get("r", 1.0)), 7),
        round(srgb_to_linear(color.get("g", 1.0)), 7),
        round(srgb_to_linear(color.get("b", 1.0)), 7),
        round(float(color.get("a", 1.0)), 7),
    ]


def linear_luminance(rgb: Sequence[float]) -> float:
    """Compute Rec.709 luminance of a linear RGB color."""
    return 0.2126 * float(rgb[0]) + 0.7152 * float(rgb[1]) + 0.0722 * float(rgb[2])


def sanitize_asset_name(raw_name: str) -> str:
    """Convert an arbitrary material or texture name into a clean UE ASCII asset identifier.

    Pure ASCII inputs preserve human-readable names unchanged. When non-ASCII characters
    (e.g. Japanese BOOTH material names such as `顔` or `髪_前`) are stripped, appends a
    deterministic 6-hex UTF-8 SHA-256 suffix so distinct assets never silently collide.
    """
    stripped = raw_name.strip()
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", stripped)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    has_non_ascii = any(ord(ch) > 127 for ch in stripped)
    if has_non_ascii:
        digest = hashlib.sha256(stripped.encode("utf-8")).hexdigest()[:6]
        return f"{cleaned}_{digest}" if cleaned else f"Material_{digest}"
    return cleaned or "Material"


def build_guid_map(unity_project_dir: Path) -> Dict[str, str]:
    """Scan Assets/ and Packages/ under a Unity project root to map 32-char GUIDs to relative paths."""
    guid_map: Dict[str, str] = {}
    for sub in ("Assets", "Packages"):
        base = unity_project_dir / sub
        if not base.is_dir():
            continue
        for root, _, files in os.walk(base):
            for fname in files:
                if not fname.endswith(".meta"):
                    continue
                meta_path = Path(root) / fname
                try:
                    head = meta_path.read_text(encoding="utf-8", errors="ignore")[:512]
                except OSError:
                    continue
                m = re.search(r"guid:\s*([0-9a-fA-F]{32})", head)
                if m:
                    asset_path = Path(str(meta_path)[:-5])
                    rel = os.path.relpath(asset_path, unity_project_dir).replace("\\", "/")
                    guid_map[m.group(1).lower()] = rel
    return guid_map


def _extract_yaml_section(text: str, section_header: str, next_headers: Sequence[str]) -> str:
    start_m = re.search(rf"^[ \t]*{re.escape(section_header)}:[ \t]*(.*)$", text, re.MULTILINE)
    if not start_m:
        return ""
    start_pos = start_m.end()
    end_pos = len(text)
    for nh in next_headers:
        nm = re.search(rf"^[ \t]*{re.escape(nh)}:", text[start_pos:], re.MULTILINE)
        if nm:
            candidate = start_pos + nm.start()
            if candidate < end_pos:
                end_pos = candidate
    return text[start_pos:end_pos]


def parse_unity_mat_yaml(
    text: str, guid_map: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    """Parse a Unity `.mat` YAML document into a structured dictionary using stdlib only."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    gmap = guid_map or {}
    info: Dict[str, Any] = {}

    m_name = re.search(r"^[ \t]*m_Name:[ \t]*(.*)$", text, re.MULTILINE)
    info["name"] = m_name.group(1).strip().strip("'\"") if m_name else ""

    m_shader = re.search(
        r"m_Shader:\s*\{fileID:\s*(-?\d+)(?:,\s*guid:\s*([0-9a-fA-F]{32}))?", text
    )
    if m_shader:
        fid = m_shader.group(1)
        g = m_shader.group(2).lower() if m_shader.group(2) else None
        is_builtin_guid = g == "0000000000000000f000000000000000"
        if not g or is_builtin_guid:
            spath = "BUILTIN"
        else:
            spath = gmap.get(g, f"UNKNOWN:{g}")
        info["shader"] = {
            "fileID": fid,
            "guid": g,
            "path": spath,
        }
    else:
        info["shader"] = {"fileID": "0", "guid": None, "path": "UNKNOWN"}

    # Keywords (Unity 2021+ m_ValidKeywords list or legacy m_ShaderKeywords string)
    kw_block = _extract_yaml_section(
        text,
        "m_ValidKeywords",
        ("m_InvalidKeywords", "m_LightmapFlags", "m_EnableInstancingVariants", "m_SavedProperties"),
    )
    if kw_block.strip():
        info["keywords"] = [
            kw.strip() for kw in re.findall(r"^\s*-\s*([^\s#]+)", kw_block, re.MULTILINE)
        ]
    else:
        m_kw = re.search(r"^[ \t]*m_ShaderKeywords:[ \t]*(.*)$", text, re.MULTILINE)
        info["keywords"] = m_kw.group(1).split() if m_kw and m_kw.group(1).strip() else []

    m_rq = re.search(r"^[ \t]*m_CustomRenderQueue:[ \t]*(-?\d+)", text, re.MULTILINE)
    info["render_queue"] = int(m_rq.group(1)) if m_rq else -1

    # stringTagMap
    tags_block = _extract_yaml_section(
        text, "stringTagMap", ("disabledShaderPasses", "m_SavedProperties")
    )
    tags: Dict[str, str] = {}
    for tm in re.finditer(r"^\s+([^:\s{}\[\]]+):\s*(.*)$", tags_block, re.MULTILINE):
        tags[tm.group(1).strip()] = tm.group(2).strip().strip("'\"")
    info["tags"] = tags

    # m_TexEnvs
    tex_block = _extract_yaml_section(
        text, "m_TexEnvs", ("m_Ints", "m_Floats", "m_Colors", "m_BuildTextureStacks")
    )
    textures: Dict[str, Dict[str, Any]] = {}
    declared_textures: List[str] = []
    entries = re.split(r"\n[ \t]+-[ \t]+", "\n" + tex_block)
    for ent in entries[1:]:
        lines = ent.strip().splitlines()
        if not lines:
            continue
        key = lines[0].rstrip(":").strip()
        if key:
            declared_textures.append(key)
        body = "\n".join(lines[1:])
        mt = re.search(
            r"m_Texture:\s*\{fileID:\s*(-?\d+)(?:,\s*guid:\s*([0-9a-fA-F]{32}))?", body
        )
        ms = re.search(r"m_Scale:\s*\{x:\s*([^,]+),\s*y:\s*([^}]+)\}", body)
        mo = re.search(r"m_Offset:\s*\{x:\s*([^,]+),\s*y:\s*([^}]+)\}", body)
        if mt and mt.group(2):
            guid = mt.group(2).lower()
            textures[key] = {
                "guid": guid,
                "path": gmap.get(guid, f"UNKNOWN:{guid}"),
                "scale": [float(ms.group(1)), float(ms.group(2))] if ms else [1.0, 1.0],
                "offset": [float(mo.group(1)), float(mo.group(2))] if mo else [0.0, 0.0],
            }

    # m_Ints
    ints_block = _extract_yaml_section(
        text, "m_Ints", ("m_Floats", "m_Colors", "m_BuildTextureStacks")
    )
    ints: Dict[str, int] = {}
    for im in re.finditer(r"-\s*([^:\s]+):\s*(-?\d+)", ints_block):
        ints[im.group(1).strip()] = int(im.group(2))

    # m_Floats
    floats_block = _extract_yaml_section(
        text, "m_Floats", ("m_Colors", "m_BuildTextureStacks")
    )
    floats: Dict[str, float] = {}
    for fm in re.finditer(r"-\s*([^:\s]+):\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)", floats_block):
        floats[fm.group(1).strip()] = float(fm.group(2))

    # m_Colors
    colors_block = _extract_yaml_section(text, "m_Colors", ("m_BuildTextureStacks",))
    colors: Dict[str, Dict[str, float]] = {}
    for cm in re.finditer(
        r"-\s*([^:\s]+):\s*\{r:\s*([^,]+),\s*g:\s*([^,]+),\s*b:\s*([^,]+),\s*a:\s*([^}]+)\}",
        colors_block,
    ):
        colors[cm.group(1).strip()] = {
            "r": float(cm.group(2)),
            "g": float(cm.group(3)),
            "b": float(cm.group(4)),
            "a": float(cm.group(5)),
        }

    info["textures"] = textures
    info["declared_textures"] = declared_textures
    info["ints"] = ints
    info["floats"] = floats
    info["colors"] = colors
    return info


def _has_num(mat: Dict[str, Any], *keys: str) -> bool:
    return any(k in mat["floats"] or k in mat["ints"] for k in keys)


def _get_num(mat: Dict[str, Any], *keys: str, default: float = 0.0) -> float:
    for k in keys:
        if k in mat["floats"]:
            return float(mat["floats"][k])
        if k in mat["ints"]:
            return float(mat["ints"][k])
    return float(default)


def _get_color_linear(
    mat: Dict[str, Any],
    key: str,
    default_srgb: Tuple[float, float, float, float],
    convert_srgb: bool = True,
) -> List[float]:
    raw = mat["colors"].get(
        key,
        {"r": default_srgb[0], "g": default_srgb[1], "b": default_srgb[2], "a": default_srgb[3]},
    )
    if convert_srgb:
        return rgba_srgb_to_linear(raw)
    return [
        round(float(raw.get("r", default_srgb[0])), 7),
        round(float(raw.get("g", default_srgb[1])), 7),
        round(float(raw.get("b", default_srgb[2])), 7),
        round(float(raw.get("a", default_srgb[3])), 7),
    ]


def _extract_hdr_emission(
    mat: Dict[str, Any],
    key: str,
    convert_srgb: bool = True,
) -> Tuple[List[float], float]:
    """Extract an emission color + intensity from a Unity [HDR] color property."""
    raw = mat["colors"].get(key)
    if not raw:
        return [1.0, 1.0, 1.0, 1.0], 0.0
    r = max(0.0, float(raw.get("r", 0.0)))
    g = max(0.0, float(raw.get("g", 0.0)))
    b = max(0.0, float(raw.get("b", 0.0)))
    peak = max(r, g, b)
    if peak <= 0.001:
        return [0.0, 0.0, 0.0, 1.0], 0.0
    if peak > 1.0:
        norm = {"r": r / peak, "g": g / peak, "b": b / peak, "a": 1.0}
        col = rgba_srgb_to_linear(norm) if convert_srgb else [
            round(norm["r"], 7), round(norm["g"], 7), round(norm["b"], 7), 1.0
        ]
        return col, peak
    col = rgba_srgb_to_linear(raw) if convert_srgb else [
        round(r, 7), round(g, 7), round(b, 7), 1.0
    ]
    return [col[0], col[1], col[2], 1.0], 1.0


def _tex_asset_stem(tex_entry: Optional[Dict[str, Any]], fallback_name: str) -> str:
    if not tex_entry:
        return fallback_name
    raw_path = tex_entry.get("path", "")
    if raw_path and not raw_path.startswith("UNKNOWN:"):
        return f"T_{sanitize_asset_name(Path(raw_path).stem)}"
    return fallback_name


def _tex_display_ref(tex_entry: Dict[str, Any]) -> str:
    raw_path = tex_entry.get("path", "")
    if raw_path and not raw_path.startswith("UNKNOWN:"):
        return raw_path
    return f"guid:{tex_entry.get('guid', 'unknown')}"


def _detect_lighting_mode(parsed: Dict[str, Any]) -> int:
    if _has_num(parsed, "_LightingMode"):
        return int(round(_get_num(parsed, "_LightingMode", default=1.0)))
    for kw in parsed.get("keywords", []):
        if kw in KEYWORD_TO_LIGHTING_MODE:
            return KEYWORD_TO_LIGHTING_MODE[kw]
    return 1


def detect_shader_type(parsed: Dict[str, Any]) -> str:
    """Auto-detect the Unity/VRChat shader family of a parsed `.mat` dictionary.

    Returns one of: 'poiyomi', 'liltoon', 'uts', 'scss', 'mochie', 'xstoon', 'arktoon', 'standard'.
    """
    shader = parsed.get("shader", {})
    shader_path = (shader.get("path") or "").lower()
    shader_guid = (shader.get("guid") or "").lower()
    shader_fid = str(shader.get("fileID") or "")

    keywords = set(parsed.get("keywords", []))
    num_keys = set(parsed.get("floats", {}).keys()) | set(parsed.get("ints", {}).keys())
    color_keys = set(parsed.get("colors", {}).keys())
    tex_keys = set(parsed.get("textures", {}).keys()) | set(parsed.get("declared_textures", []))
    all_props = num_keys | color_keys | tex_keys

    # Pass 1: Definitive resolved shader path / official GUID / Unity built-in fileID
    if (
        shader_guid in LILTOON_ALL_GUIDS
        or "liltoon" in shader_path
        or bool(re.search(r"(^|[/\\_])lts([_.]|$|l|multi)", shader_path))
    ):
        return "liltoon"

    if any(tok in shader_path for tok in ("crosstone", "scss", "flat lit toon", "flatlittoon", "silent")):
        return "scss"

    if any(
        tok in shader_path
        for tok in ("unitychantoonshader", "toon_doubleshade", "unitytoon", "com.unity.toonshader", "uts2", "uts3", "/uts/")
    ):
        return "uts"

    if "mochie" in shader_path:
        return "mochie"

    if "poiyomi" in shader_path:
        return "poiyomi"

    if any(tok in shader_path for tok in ("xstoon", "xiexe")):
        return "xstoon"

    if "arktoon" in shader_path:
        return "arktoon"

    if (
        shader_fid in ("45", "46")
        or shader_guid in URP_LIT_GUIDS
        or ("standard" in shader_path and "mochie" not in shader_path)
        or shader_path.endswith("lit.shader")
        or "universal render pipeline" in shader_path
        or "/urp/" in shader_path
    ):
        return "standard"

    # Pass 2: Property and keyword fingerprints (works without --unity-project)
    poiyomi_exclusive = {
        "_LightingMode",
        "_EnableOutlines",
        "_LineWidth",
        "_LineColor",
        "_MatcapEnable",
        "_MatCapEnable",
        "_EnableRimLighting",
        "_MochieBRDF",
        "_MochieMetallicMultiplier",
        "_MochieRoughnessMultiplier",
        "_ShadowBorderMapToggle",
        "_LightingWrappedWrap",
        "_LightingShadowColor",
        "_ToonRamp",
        "_MatcapAddToLight",
        "_MatCapAddToLight",
        "_OutlineTintMix",
        "_OutlineEmission",
    }
    has_poiyomi_kw = any(
        k.startswith("_LIGHTINGMODE_") or k in ("POI_RIM", "POI_MATCAP0", "POI_AUDIOLINK", "_OUTLINES")
        for k in keywords
    )
    has_poiyomi_marker = has_poiyomi_kw or bool(all_props & poiyomi_exclusive)

    arktoon_markers = {
        "_Shadowborder",
        "_ShadowborderBlur",
        "_OutlineTextureColorRate",
        "_UseShadowCap",
        "_CustomShadow2nd",
        "_ShadowPlanB2border",
        "_MatcapTexture",
    }
    has_arktoon_marker = bool(all_props & arktoon_markers)

    # 1. lilToon
    liltoon_markers = {
        "_lilToonVersion",
        "_TransparentMode",
        "_UseShadow",
        "_UseMatCap",
        "_MatCapBlendMode",
        "_RimFresnelPower",
        "_OutlineLitApplyTex",
        "_AsUnlit",
        "_MatCapTex",
        "_UseReflection",
        "_UseBumpMap",
        "_UseAudioLink",
        "_UseEmission",
    }
    if not has_poiyomi_marker and not has_arktoon_marker:
        if (all_props & liltoon_markers) or ("_UseRim" in all_props) or ("_UseOutline" in all_props):
            return "liltoon"

    # 2. SCSS (Silent's Cel Shading Shader)
    scss_markers = {
        "_CrosstoneToneSeparation",
        "_LightingCalculationType",
        "_outline_width",
        "_outline_color",
        "_OutlineMode",
        "_OutlineCalculationMode",
        "_FresnelTint",
        "_UseFresnel",
        "_ShadowLift",
        "_Matcap1Blend",
        "_Matcap1Strength",
    }
    if (all_props & scss_markers) or ({"_Matcap1", "_Matcap1Tint"} <= all_props):
        return "scss"

    # 3. UTS2 / UTS3 (Unity-Chan Toon Shader)
    uts_markers = {
        "_BaseColor_Step",
        "_BaseShade_Feather",
        "_ShadeColor_Step",
        "_1st2nd_Shades_Feather",
        "_Outline_Width",
        "_Outline_Color",
        "_Is_BlendBaseColor",
        "_MatCap_Sampler",
        "_RimLight",
        "_RimLight_InsideMask",
        "_Emissive_Tex",
        "_TransparentEnabled",
        "_ClippingMode",
        "_Set_1st_ShadePosition",
        "_Is_NormalMapToBase",
    }
    if all_props & uts_markers:
        return "uts"

    # 4. Mochie Uber / Mochie Standard
    mochie_markers = {
        "_OutlineThicc",
        "_OutlineMult",
        "_PBRWorkflow",
        "_ShadowToggle",
        "_RimLighting",
        "_RimCol",
        "_MatcapToggle",
        "_MatcapBlending",
        "_EmissIntensity",
        "_RampWidth0",
        "_RampPos",
        "_AudioLinkToggle",
        "_PrimaryWorkflow",
        "_SmoothnessToggle",
        "_RoughnessStrength",
        "_MetallicStrength",
        "_PackedRoughnessStrength",
        "_PackedMetallicStrength",
        "_PackedMap",
    }
    if all_props & mochie_markers:
        return "mochie"

    # 5. Poiyomi Toon 9.3 / 10.x
    if has_poiyomi_marker:
        return "poiyomi"

    # 6. XSToon 3.0
    if (
        "_ShadowType" in all_props
        or "_OutlineAlbedoTint" in all_props
        or {"_RimIntensity", "_RimRange"} <= all_props
        or {"_ShadowRange", "_ShadowSharpness"} <= all_props
    ):
        return "xstoon"

    # 7. Arktoon
    if has_arktoon_marker:
        return "arktoon"

    # 8. Unity Standard / URP Lit fallback
    return "standard"


def _append_universal_texture_notes(
    parsed: Dict[str, Any],
    mi_name: str,
    warnings: List[str],
    *,
    skip_normal_warning: bool = False,
    skip_mro_warning: bool = False,
) -> None:
    """Append OpenGL->DirectX normal flip and linear MRO packing guidance notes."""
    assigned_textures: Dict[str, Dict[str, Any]] = parsed.get("textures", {})

    # 1. OpenGL (+Y) -> DirectX (-Y) normal flip reminder
    if not skip_normal_warning:
        normal_hits: List[str] = []
        for nprop in NORMAL_TEXTURE_PROPS:
            if nprop in assigned_textures:
                normal_hits.append(f"{nprop} ({_tex_display_ref(assigned_textures[nprop])})")
        if normal_hits:
            warnings.append(
                f"{mi_name}: Normal map detected [{', '.join(normal_hits)}]; Unity normal maps use OpenGL (+Y) "
                f"while UE5 expects DirectX (-Y). Flip green channel via "
                f"`python tools/pack_mro.py --flip-normal-y <in.png> --normal-output <out.png>` "
                f"or set `\"flip_green_channel\": true` in `textures_to_import`."
            )

    # 2. AO / Metallic / Roughness / Occlusion -> packed linear MRO reminder
    if not skip_mro_warning:
        mro_hits: List[str] = []
        for prop, hint in MRO_TEXTURE_HINTS.items():
            if prop in assigned_textures:
                mro_hits.append(f"{prop} ({_tex_display_ref(assigned_textures[prop])}; {hint})")
        if mro_hits:
            warnings.append(
                f"{mi_name}: PBR/AO/occlusion texture(s) referenced [{'; '.join(mro_hits)}]; "
                f"pack into a single linear 8-bit RGB MRO texture (R=Metallic, G=Roughness, B=AO) via "
                f"`python tools/pack_mro.py`, assign `textures.MRO`, and set `UseMRO = 1.0`."
            )


def _build_visor_spec(
    textures: Dict[str, str],
    opacity: float,
    matcap_add_to_light: float,
    tint_linear: List[float],
    fresnel_strength: float = 0.28,
    fresnel_color: Optional[List[float]] = None,
) -> Dict[str, Any]:
    fcol = fresnel_color if fresnel_color is not None else [0.75, 0.94, 1.0, 1.0]
    return {
        "master": "visor",
        "textures": textures,
        "scalars": {
            "OpacityVal": round(_clamp01(opacity), 4),
            "MatCapAddToLight": round(max(0.0, matcap_add_to_light), 4),
            "FresnelRimStrength": round(max(0.0, fresnel_strength), 4),
            "OverallBrightness": 1.0,
        },
        "vectors": {
            "TintColor": [tint_linear[0], tint_linear[1], tint_linear[2], 1.0],
            "FresnelColor": [fcol[0], fcol[1], fcol[2], 1.0],
        },
    }


def _resolve_masked_role(
    parsed: Dict[str, Any],
    *,
    is_cutout: bool,
    cutoff_keys: Sequence[str] = ("_Cutoff",),
    cull_keys: Sequence[str] = ("_Cull",),
) -> Tuple[str, Optional[float]]:
    """Route Cutout or Two-Sided Opaque (_Cull == 0) materials to 'masked' + AlphaCutoff."""
    if is_cutout:
        return "masked", _clamp01(_get_num(parsed, *cutoff_keys, default=0.5))
    if _has_num(parsed, *cull_keys) and _get_num(parsed, *cull_keys, default=2.0) <= 0.5:
        return "masked", 0.0
    return "surface", None


def _build_surface_spec(
    *,
    textures: Dict[str, str],
    ue_mode: int,
    pbr_mix: float,
    metallic_val: float,
    roughness_val: float,
    normal_strength: float,
    shadow_border: float,
    shadow_blur: float,
    shadow_strength: float,
    use_pre_step_ao: float,
    ao_min: float,
    ao_max: float,
    em_strength: float,
    base_col: List[float],
    shadow_col_lin: List[float],
    shadow_border_col_lin: List[float],
    shadow_2nd_strength: float = 0.0,
    shadow_2nd_border: float = 0.0,
    shadow_2nd_blur: float = 0.1,
    shadow_2nd_col_lin: Optional[List[float]] = None,
    shadow_3rd_strength: float = 0.0,
    shadow_3rd_border: float = 0.0,
    shadow_3rd_blur: float = 0.1,
    shadow_3rd_col_lin: Optional[List[float]] = None,
    ramp_offset: float = 0.0,
    wrapped_wrap: float = 0.5,
    wrapped_start: float = 0.0,
    wrapped_end: float = 0.5,
    rim_strength: float = 0.0,
    rim_width: float = 0.5,
    rim_sharp: float = 0.25,
    rim_lmask: float = 0.0,
    rim_col_lin: Optional[List[float]] = None,
    anti_rim_strength: float = 0.0,
    anti_rim_col_lin: Optional[List[float]] = None,
    matcap_enabled: bool = False,
    mc_add: float = 0.0,
    mc_mul: float = 0.0,
    mc_rep: float = 0.0,
    mc_col_lin: Optional[List[float]] = None,
    em_color_lin: Optional[List[float]] = None,
    master_role: str = "surface",
    alpha_cutoff: Optional[float] = None,
) -> Dict[str, Any]:
    is_flat = ue_mode == 5
    is_realistic = ue_mode == 6
    resolved_pbr_mix = 1.0 if is_realistic else (0.08 if is_flat else pbr_mix)

    scalars: Dict[str, float] = {
        "ShadingMode": float(ue_mode),
        "PBRMix": round(resolved_pbr_mix, 4),
        "MetallicPBRBoost": 0.0,
        "UseMRO": 0.0,
        "MetallicValue": round(_clamp01(metallic_val), 4),
        "RoughnessValue": round(_clamp01(roughness_val), 4),
        "NormalStrength": round(max(0.0, normal_strength), 4),
        "ShadowBorder": round(shadow_border, 6),
        "ShadowBlur": round(shadow_blur, 6),
        "ShadowStrength": round(shadow_strength, 6),
        "UsePreStepAO": float(use_pre_step_ao),
        "AOShiftMin": round(ao_min, 4),
        "AOShiftMax": round(ao_max, 4),
        "EmissionStrength": round(max(0.0, em_strength), 4),
        "LightColorTintStrength": 0.22,
        "OverallBrightness": 0.95 if is_flat else 1.05,
    }
    if master_role == "masked":
        scalars["AlphaCutoff"] = round(_clamp01(0.5 if alpha_cutoff is None else alpha_cutoff), 4)
    if shadow_2nd_strength > 0.0:
        scalars["Shadow2ndBorder"] = round(shadow_2nd_border, 6)
        scalars["Shadow2ndBlur"] = round(shadow_2nd_blur, 6)
        scalars["Shadow2ndStrength"] = round(_clamp01(shadow_2nd_strength), 4)
    if shadow_3rd_strength > 0.0:
        scalars["Shadow3rdBorder"] = round(shadow_3rd_border, 6)
        scalars["Shadow3rdBlur"] = round(shadow_3rd_blur, 6)
        scalars["Shadow3rdStrength"] = round(_clamp01(shadow_3rd_strength), 4)
    if ue_mode == 0:
        scalars["RampOffset"] = round(ramp_offset, 5)
    if ue_mode in (2, 3, 7):
        scalars["WrappedWrap"] = round(max(0.0, wrapped_wrap), 4)
        scalars["WrappedGradStart"] = round(_clamp01(wrapped_start), 4)
        scalars["WrappedGradEnd"] = round(_clamp01(wrapped_end), 4)
    if rim_strength > 0.0 or anti_rim_strength > 0.0:
        scalars["RimWidth"] = round(_clamp01(rim_width), 4)
        scalars["RimSharpness"] = round(_clamp01(rim_sharp), 4)
    if rim_strength > 0.0:
        scalars["RimStrength"] = round(max(0.0, rim_strength), 4)
        scalars["RimLightMask"] = round(_clamp01(rim_lmask), 4)
    if anti_rim_strength > 0.0:
        scalars["AntiRimStrength"] = round(max(0.0, anti_rim_strength), 4)
    if matcap_enabled and (mc_add > 0.0 or mc_mul > 0.0 or mc_rep > 0.0):
        scalars["MatCapAdd"] = round(max(0.0, mc_add), 4)
        scalars["MatCapMultiply"] = round(_clamp01(mc_mul), 4)
        scalars["MatCapReplace"] = round(_clamp01(mc_rep), 4)

    vectors: Dict[str, List[float]] = {
        "TintColor": [base_col[0], base_col[1], base_col[2], 1.0],
        "ShadowColor": [shadow_col_lin[0], shadow_col_lin[1], shadow_col_lin[2], 1.0],
        "ShadowBorderColor": [
            shadow_border_col_lin[0],
            shadow_border_col_lin[1],
            shadow_border_col_lin[2],
            1.0,
        ],
    }
    if shadow_2nd_strength > 0.0 and shadow_2nd_col_lin is not None:
        vectors["Shadow2ndColor"] = [
            shadow_2nd_col_lin[0],
            shadow_2nd_col_lin[1],
            shadow_2nd_col_lin[2],
            1.0,
        ]
    if shadow_3rd_strength > 0.0 and shadow_3rd_col_lin is not None:
        vectors["Shadow3rdColor"] = [
            shadow_3rd_col_lin[0],
            shadow_3rd_col_lin[1],
            shadow_3rd_col_lin[2],
            1.0,
        ]
    if em_strength > 0.0 and em_color_lin is not None:
        vectors["EmissionColor"] = [em_color_lin[0], em_color_lin[1], em_color_lin[2], 1.0]
    if rim_strength > 0.0 and rim_col_lin is not None:
        vectors["RimColor"] = [rim_col_lin[0], rim_col_lin[1], rim_col_lin[2], 1.0]
    if anti_rim_strength > 0.0 and anti_rim_col_lin is not None:
        vectors["AntiRimColor"] = [
            anti_rim_col_lin[0],
            anti_rim_col_lin[1],
            anti_rim_col_lin[2],
            1.0,
        ]
    if matcap_enabled and (mc_add > 0.0 or mc_mul > 0.0 or mc_rep > 0.0) and mc_col_lin is not None:
        vectors["MatCapColor"] = [mc_col_lin[0], mc_col_lin[1], mc_col_lin[2], 1.0]

    return {
        "master": master_role,
        "textures": textures,
        "scalars": scalars,
        "vectors": vectors,
    }


def _convert_poiyomi(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert Poiyomi Toon 9.3 / 10.x `.mat` dict into (ue5_mi_spec, outline_spec, warnings)."""
    warnings: List[str] = []
    keywords = set(parsed.get("keywords", []))
    mode = int(round(_get_num(parsed, "_Mode", default=0.0)))
    render_type = parsed.get("tags", {}).get("RenderType", "")
    base_col = _get_color_linear(parsed, "_Color", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)
    alpha = base_col[3]

    if _get_num(parsed, "_EnableAudioLink", default=0.0) >= 0.5 or any("AUDIOLINK" in k for k in keywords):
        warnings.append(
            f"{mi_name}: AudioLink properties detected; UE5 runtime has no AudioLink feed (omitted)."
        )
    if (
        _get_num(parsed, "_EnableGrabpass", "_GrabPassEnabled", "_RefractionEnabled", "_GrabMode", default=0.0) >= 0.5
        or any("REFRACTION" in k or "GRABPASS" in k for k in keywords)
    ):
        warnings.append(
            f"{mi_name}: GrabPass/Refraction detected; use M_CrossShade_Visor translucent MatCap+Fresnel instead."
        )
    if (
        _get_num(parsed, "_EnableFur", default=0.0) >= 0.5
        or any(k in parsed["textures"] for k in ("_FurMask", "_FurLengthMask", "_FurVector"))
    ):
        warnings.append(
            f"{mi_name}: Poiyomi Fur shell properties detected; multi-shell geometry fur is not reproduced in single-pass M_CrossShade_Surface."
        )

    matcap_enabled = (
        _get_num(parsed, "_MatCapEnable", "_MatcapEnable", default=0.0) >= 0.5
        or "POI_MATCAP0" in keywords
        or "_Matcap" in parsed["textures"]
        or "_MatCap" in parsed["textures"]
    )
    is_cutout = mode == 1 or render_type.lower() == "transparentcutout" or "_ALPHATEST_ON" in keywords
    is_translucent = (not is_cutout) and (
        mode >= 2 or render_type.lower() == "transparent" or (alpha < 0.99 and matcap_enabled)
    )

    # Extract optional outline specification (Poiyomi _LineWidth is 1:1 cm)
    outlines_enabled = (
        _get_num(parsed, "_EnableOutlines", "_OutlineEnable", default=0.0) >= 0.5
        or "_OUTLINES" in keywords
    )
    outline_spec: Optional[Dict[str, Any]] = None
    if outlines_enabled:
        line_width_cm = _get_num(parsed, "_LineWidth", default=0.20)
        line_color_lin = _get_color_linear(
            parsed, "_LineColor", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
        outline_spec = {
            "width": round(max(0.0, line_width_cm), 5),
            "color_linear": line_color_lin,
            "tint_mix": round(_clamp01(_get_num(parsed, "_OutlineTintMix", default=0.0)), 4),
            "emission": round(max(0.0, _get_num(parsed, "_OutlineEmission", default=0.0)), 4),
            "fixed_size": _get_num(parsed, "_OutlineFixedSize", default=1.0) >= 0.5,
            "fix_width": _get_num(parsed, "_OutlineFixWidth", default=0.5),
            "max_distance_m": _get_num(parsed, "_OutlinesMaxDistance", default=1.0),
        }

    # Translucent / MatCap Visor path
    if is_translucent and matcap_enabled:
        mc_add = _get_num(
            parsed,
            "_MatcapAddToLight",
            "_MatCapAddToLight",
            "_MatcapAdd",
            "_MatCapAdd",
            "_MatcapStrength",
            "_MatCapStrength",
            default=0.5,
        )
        textures: Dict[str, str] = {}
        if "_MainTex" in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
        mc_key = "_Matcap" if "_Matcap" in parsed["textures"] else "_MatCap"
        if mc_key in parsed["textures"]:
            textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_key], f"T_{mi_name}_MatCap")
        spec = _build_visor_spec(
            textures=textures,
            opacity=alpha,
            matcap_add_to_light=mc_add,
            tint_linear=base_col,
        )
        return spec, outline_spec, warnings

    # Opaque surface path: detect all 9 Poiyomi lighting modes (7 native: 0,1,2,3,5,6,7)
    raw_mode = _detect_lighting_mode(parsed)
    if raw_mode in SUPPORTED_SHADING_MODES:
        ue_mode = raw_mode
    else:  # ShadeMap (4), SDF (8), or unknown -> MultilayerMath fallback
        ue_mode = 1
        warnings.append(
            f"{mi_name}: Poiyomi _LightingMode={raw_mode} ({LIGHTING_MODE_NAMES.get(raw_mode, 'Unknown')}) "
            f"has no 1:1 equivalent in M_CrossShade_Surface; approximated as MultilayerMath (ShadingMode=1)."
        )

    shadow_border = _get_num(parsed, "_ShadowBorder", default=0.279)
    shadow_blur = _get_num(parsed, "_ShadowBlur", default=0.359)
    shadow_strength = _get_num(parsed, "_ShadowStrength", default=1.0)

    if ue_mode in (0, 2, 3, 7) and "_LightingShadowColor" in parsed["colors"]:
        shadow_col_lin = _get_color_linear(
            parsed, "_LightingShadowColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
        )
    elif ue_mode == 0:
        shadow_col_lin = [1.0, 1.0, 1.0, 1.0]
    else:
        shadow_col_lin = _get_color_linear(
            parsed, "_ShadowColor", (0.8113, 0.8113, 0.8113, 1.0), convert_srgb=convert_srgb_colors
        )

    shadow_border_col_lin = _get_color_linear(
        parsed, "_ShadowBorderColor", (0.8392, 0.8392, 0.8392, 1.0), convert_srgb=convert_srgb_colors
    )
    shadow_2nd_col_lin = _get_color_linear(
        parsed, "_Shadow2ndColor", (0.0, 0.0, 0.0, 0.0), convert_srgb=convert_srgb_colors
    )
    shadow_2nd_strength = _clamp01(shadow_2nd_col_lin[3])
    shadow_2nd_border = _get_num(parsed, "_Shadow2ndBorder", default=0.0)
    shadow_2nd_blur = _get_num(parsed, "_Shadow2ndBlur", default=0.1)

    use_pre_step_ao = (
        1.0
        if (
            _get_num(parsed, "_ShadowBorderMapToggle", default=0.0) >= 0.5
            and _get_num(parsed, "_ShadowPostAO", default=0.0) < 0.5
        )
        else 0.0
    )
    ao_shift = parsed["colors"].get("_ShadowAOShift")
    ao_min = float(ao_shift["r"]) if ao_shift else 0.3
    ao_max = float(ao_shift["g"]) if ao_shift else 1.0
    if ao_max <= ao_min:
        ao_min, ao_max = 0.3, 1.0

    ramp_offset = _get_num(parsed, "_ShadowOffset", default=0.0)
    wrapped_wrap = _get_num(parsed, "_LightingWrappedWrap", default=0.5)
    wrapped_start = _get_num(parsed, "_LightingGradientStart", default=0.0)
    wrapped_end = _get_num(parsed, "_LightingGradientEnd", default=0.5)

    # Metallic / Roughness scalar fallback (Poiyomi 9.3 + 10.0 Mochie BRDF delta)
    mochie_brdf = _get_num(parsed, "_MochieBRDF", default=0.0) >= 0.5
    if mochie_brdf and _has_num(parsed, "_MochieMetallicMultiplier"):
        metallic_val = _clamp01(_get_num(parsed, "_MochieMetallicMultiplier", default=0.0))
    else:
        metallic_val = _clamp01(_get_num(parsed, "_MochieMetallic", "_Metallic", default=0.0))

    if _has_num(parsed, "_MochieRoughness"):
        roughness_val = _clamp01(_get_num(parsed, "_MochieRoughness", default=0.5))
    elif mochie_brdf and _has_num(parsed, "_MochieRoughnessMultiplier"):
        # In Poiyomi 10.0 Mochie BRDF, _MochieRoughnessMultiplier is labeled Smoothness
        roughness_val = 1.0 - _clamp01(_get_num(parsed, "_MochieRoughnessMultiplier", default=0.5))
    elif _has_num(parsed, "_MochieSmoothness", "_Smoothness", "_Glossiness"):
        smooth = _clamp01(_get_num(parsed, "_MochieSmoothness", "_Smoothness", "_Glossiness", default=0.5))
        roughness_val = 1.0 - smooth
    else:
        roughness_val = 0.5

    bump_scale = _get_num(parsed, "_BumpScale", default=1.0)

    # Emission
    em_enabled = (
        _get_num(parsed, "_EnableEmission", "_EmissionEnabled", default=0.0) >= 0.5
        or "_EMISSION" in keywords
    )
    em_strength = _get_num(parsed, "_EmissionStrength", default=0.0) if em_enabled else 0.0
    em_color_lin = _get_color_linear(
        parsed, "_EmissionColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )

    # Rim lighting (Poiyomi 9.3 _RimSharpness + Poiyomi 10.0 _RimBlur & _RimLightColor)
    rim_enabled = (
        _get_num(parsed, "_EnableRimLighting", default=0.0) >= 0.5
        or "POI_RIM" in keywords
    )
    rim_strength = max(0.0, _get_num(parsed, "_RimStrength", default=0.0)) if rim_enabled else 0.0
    rim_width = _clamp01(_get_num(parsed, "_RimWidth", default=0.5))
    if _has_num(parsed, "_RimSharpness"):
        rim_sharp = _clamp01(_get_num(parsed, "_RimSharpness", default=0.25))
    elif _has_num(parsed, "_RimBlur"):
        rim_sharp = _clamp01(1.0 - _get_num(parsed, "_RimBlur", default=0.65))
    else:
        rim_sharp = 0.25
    rim_lmask = _clamp01(_get_num(parsed, "_RimEnableLighting", default=0.0))
    rim_col_key = "_RimColor" if "_RimColor" in parsed["colors"] else "_RimLightColor"
    rim_col_lin = _get_color_linear(
        parsed, rim_col_key, (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )

    # Opaque MatCap
    mc_add = 0.0
    mc_mul = 0.0
    mc_rep = 0.0
    mc_col_lin = [1.0, 1.0, 1.0, 1.0]
    if matcap_enabled:
        mc_add = max(
            0.0,
            _get_num(parsed, "_MatcapAdd", "_MatCapAdd", "_MatcapAddToLight", "_MatCapAddToLight", default=0.0),
        )
        mc_mul = _clamp01(_get_num(parsed, "_MatcapMultiply", "_MatCapMultiply", default=0.0))
        mc_rep = _clamp01(_get_num(parsed, "_MatcapReplace", "_MatCapReplace", default=0.0))
        mc_col_key = "_MatcapColor" if "_MatcapColor" in parsed["colors"] else "_MatCapColor"
        mc_col_lin = _get_color_linear(
            parsed, mc_col_key, (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
        )

    textures: Dict[str, str] = {}
    if "_MainTex" in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
    if "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")
    if em_enabled and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")
    if ue_mode == 0 and "_ToonRamp" in parsed["textures"]:
        textures["RampTex"] = _tex_asset_stem(parsed["textures"]["_ToonRamp"], f"T_{mi_name}_Ramp")
    if matcap_enabled:
        mc_key = "_Matcap" if "_Matcap" in parsed["textures"] else "_MatCap"
        if mc_key in parsed["textures"]:
            textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_key], f"T_{mi_name}_MatCap")

    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=is_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=ue_mode,
        pbr_mix=pbr_mix,
        metallic_val=metallic_val,
        roughness_val=roughness_val,
        normal_strength=bump_scale,
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=shadow_strength,
        use_pre_step_ao=use_pre_step_ao,
        ao_min=ao_min,
        ao_max=ao_max,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=shadow_border_col_lin,
        shadow_2nd_strength=shadow_2nd_strength,
        shadow_2nd_border=shadow_2nd_border,
        shadow_2nd_blur=shadow_2nd_blur,
        shadow_2nd_col_lin=shadow_2nd_col_lin,
        ramp_offset=ramp_offset,
        wrapped_wrap=wrapped_wrap,
        wrapped_start=wrapped_start,
        wrapped_end=wrapped_end,
        rim_strength=rim_strength,
        rim_width=rim_width,
        rim_sharp=rim_sharp,
        rim_lmask=rim_lmask,
        rim_col_lin=rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=mc_mul,
        mc_rep=mc_rep,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


def _convert_liltoon(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert lilToon 1.x / 2.x `.mat` dict into (ue5_mi_spec, outline_spec, warnings)."""
    warnings: List[str] = []
    shader = parsed.get("shader", {})
    shader_guid = (shader.get("guid") or "").lower()
    shader_path = (shader.get("path") or "").lower()
    render_type = parsed.get("tags", {}).get("RenderType", "")

    trans_mode = int(round(_get_num(parsed, "_TransparentMode", default=0.0)))
    base_col = _get_color_linear(parsed, "_Color", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)
    alpha = base_col[3]

    # Unsupported feature warnings
    if _get_num(parsed, "_UseAudioLink", default=0.0) >= 0.5:
        warnings.append(
            f"{mi_name}: lilToon AudioLink (_UseAudioLink) detected; UE5 runtime has no AudioLink feed (omitted)."
        )
    if (
        trans_mode in (4, 5)
        or shader_guid in LILTOON_FUR_GUIDS
        or "lts_fur" in shader_path
        or "_FurVector" in parsed["textures"]
        or _get_num(parsed, "_FurLayerNum", default=0.0) > 0.0
    ):
        warnings.append(
            f"{mi_name}: lilToon Fur shader/properties detected; geometry fur shells are not reproduced in M_CrossShade_Surface."
        )
    if (
        trans_mode in (3, 6)
        or shader_guid in LILTOON_REFRACTION_GEM_GUIDS
        or "lts_ref" in shader_path
        or "lts_gem" in shader_path
    ):
        warnings.append(
            f"{mi_name}: lilToon Refraction/Gem mode detected; approximated with translucent M_CrossShade_Visor MatCap+Fresnel."
        )
    for flag, label in (
        ("_UseMatCap2nd", "2nd MatCap"),
        ("_UseEmission2nd", "2nd Emission"),
        ("_UseRimShade", "RimShade"),
        ("_UseBacklight", "Backlight"),
        ("_UseGlitter", "Glitter"),
    ):
        if _get_num(parsed, flag, default=0.0) >= 0.5:
            warnings.append(
                f"{mi_name}: lilToon {label} ({flag}) detected; no 1:1 slot in M_CrossShade_Surface (omitted)."
            )
    if "_OutlineTex" in parsed["textures"]:
        warnings.append(
            f"{mi_name}: lilToon outline texture (_OutlineTex) detected; M_CrossShade_Outline uses solid/base-tinted color."
        )

    # Outlines (lilToon _OutlineWidth is 1:1 cm; outline shader variants set _UseOutline=0!)
    is_outline_shader = (
        shader_guid in LILTOON_OUTLINE_GUIDS
        or bool(re.search(r"lts[a-z]*_o(o)?(\b|[._/\\])", shader_path))
        or "outline" in shader_path
    )
    outlines_enabled = _get_num(parsed, "_UseOutline", default=0.0) >= 0.5 or is_outline_shader
    outline_spec: Optional[Dict[str, Any]] = None
    if outlines_enabled:
        ol_width_cm = max(0.0, _get_num(parsed, "_OutlineWidth", default=0.08))
        ol_col_lin = _get_color_linear(
            parsed, "_OutlineColor", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
        tint_mix = 1.0 if _get_num(parsed, "_OutlineLitApplyTex", default=0.0) >= 0.5 else 0.0
        outline_spec = {
            "width": round(ol_width_cm, 5),
            "color_linear": ol_col_lin,
            "tint_mix": tint_mix,
            "emission": 0.0,
        }

    # MatCap
    matcap_enabled = _get_num(parsed, "_UseMatCap", default=0.0) >= 0.5
    mc_col_lin = _get_color_linear(
        parsed, "_MatCapColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    mc_raw_alpha = float(parsed["colors"].get("_MatCapColor", {}).get("a", 1.0))
    mc_strength = max(0.0, _get_num(parsed, "_MatCapBlend", default=1.0) * mc_raw_alpha) if matcap_enabled else 0.0
    mc_add = 0.0
    mc_mul = 0.0
    mc_rep = 0.0
    if matcap_enabled and mc_strength > 0.0:
        is_lite = (
            shader_guid in LILTOON_LITE_GUIDS
            or "ltsl" in shader_path
            or (_has_num(parsed, "_MatCapMul") and not _has_num(parsed, "_MatCapBlendMode"))
        )
        if is_lite:
            if _get_num(parsed, "_MatCapMul", default=0.0) >= 0.5:
                mc_mul = _clamp01(mc_strength)
            else:
                mc_add = mc_strength
        else:
            mc_bmode = int(round(_get_num(parsed, "_MatCapBlendMode", default=1.0)))
            if mc_bmode == 0:
                mc_rep = _clamp01(mc_strength)
            elif mc_bmode == 1:
                mc_add = mc_strength
            elif mc_bmode == 2:
                mc_add = mc_strength
                warnings.append(
                    f"{mi_name}: lilToon MatCap Screen blend mode (_MatCapBlendMode=2) approximated as Additive (MatCapAdd)."
                )
            else:
                mc_mul = _clamp01(mc_strength)

    # Translucent / Refraction / Gem -> Visor; Cutout -> Masked
    keywords = set(parsed.get("keywords", []))
    is_cutout = (
        trans_mode in (1, 5)
        or shader_guid in LILTOON_CUTOUT_GUIDS
        or "cutout" in shader_path
        or render_type.lower() == "transparentcutout"
        or "_ALPHATEST_ON" in keywords
    )
    is_translucent = (not is_cutout) and (
        trans_mode in (2, 3, 6)
        or shader_guid in LILTOON_TRANSPARENT_GUIDS
        or any(tok in shader_path for tok in ("lts_trans", "lts_ref", "lts_gem", "transparent"))
        or render_type.lower() == "transparent"
    )
    mc_tex_key = (
        "_MatCapTex"
        if "_MatCapTex" in parsed["textures"]
        else ("_MatCap" if "_MatCap" in parsed["textures"] else "_Matcap")
    )
    if is_translucent:
        textures: Dict[str, str] = {}
        if "_MainTex" in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
        if matcap_enabled and mc_tex_key in parsed["textures"]:
            textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_tex_key], f"T_{mi_name}_MatCap")
        fresnel_col = (
            _get_color_linear(parsed, "_RimColor", (0.75, 0.94, 1.0, 1.0), convert_srgb=convert_srgb_colors)
            if _get_num(parsed, "_UseRim", default=0.0) >= 0.5 and "_RimColor" in parsed["colors"]
            else [0.75, 0.94, 1.0, 1.0]
        )
        spec = _build_visor_spec(
            textures=textures,
            opacity=alpha,
            matcap_add_to_light=mc_strength if matcap_enabled else 0.0,
            tint_linear=base_col,
            fresnel_color=fresnel_col,
        )
        return spec, outline_spec, warnings

    # Opaque shading: Flat if _AsUnlit >= 0.99 or _UseShadow < 0.5, else MultilayerMath (1)
    as_unlit = _get_num(parsed, "_AsUnlit", default=0.0)
    use_shadow = _get_num(parsed, "_UseShadow", default=1.0) >= 0.5
    ue_mode = 5 if (as_unlit >= 0.99 or not use_shadow) else 1

    shadow_col_lin = _get_color_linear(
        parsed, "_ShadowColor", (0.82, 0.76, 0.85, 1.0), convert_srgb=convert_srgb_colors
    )
    shadow_border = _get_num(parsed, "_ShadowBorder", default=0.5)
    shadow_blur = _get_num(parsed, "_ShadowBlur", default=0.1)
    shadow_strength = _get_num(parsed, "_ShadowStrength", default=1.0)

    # lilToon disables border coloration when _ShadowBorderRange == 0
    if _has_num(parsed, "_ShadowBorderRange"):
        border_range = _get_num(parsed, "_ShadowBorderRange", default=0.0)
        if border_range > 0.0:
            shadow_border_col_lin = _get_color_linear(
                parsed, "_ShadowBorderColor", (1.0, 0.1, 0.0, 1.0), convert_srgb=convert_srgb_colors
            )
        else:
            shadow_border_col_lin = [0.0, 0.0, 0.0, 1.0]
    elif "_ShadowBorderColor" in parsed["colors"]:
        shadow_border_col_lin = _get_color_linear(
            parsed, "_ShadowBorderColor", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
    else:
        shadow_border_col_lin = [0.0, 0.0, 0.0, 1.0]

    shadow_2nd_col_lin = _get_color_linear(
        parsed, "_Shadow2ndColor", (0.0, 0.0, 0.0, 0.0), convert_srgb=convert_srgb_colors
    )
    shadow_2nd_strength = _clamp01(shadow_2nd_col_lin[3])
    shadow_2nd_border = _get_num(parsed, "_Shadow2ndBorder", default=0.15)
    shadow_2nd_blur = _get_num(parsed, "_Shadow2ndBlur", default=0.1)

    shadow_3rd_col_lin = _get_color_linear(
        parsed, "_Shadow3rdColor", (0.0, 0.0, 0.0, 0.0), convert_srgb=convert_srgb_colors
    )
    shadow_3rd_strength = _clamp01(shadow_3rd_col_lin[3])
    shadow_3rd_border = _get_num(parsed, "_Shadow3rdBorder", default=0.05)
    shadow_3rd_blur = _get_num(parsed, "_Shadow3rdBlur", default=0.1)

    # lilToon _ShadowAOShift = (scale1, offset1, scale2, offset2) -> saturate(mask * scale1 + offset1)
    ao_shift = parsed["colors"].get("_ShadowAOShift")
    if ao_shift is not None:
        scale1 = float(ao_shift.get("r", 1.0))
        offset1 = float(ao_shift.get("g", 0.0))
        if abs(scale1) > 1e-6:
            ao_min = _clamp01(-offset1 / scale1)
            ao_max = _clamp01((1.0 - offset1) / scale1)
            if ao_max <= ao_min:
                ao_min, ao_max = 0.0, 1.0
        else:
            ao_min, ao_max = 0.0, 1.0
    else:
        ao_min, ao_max = 0.0, 1.0

    use_pre_step_ao = (
        1.0
        if ("_ShadowBorderMask" in parsed["textures"] and _get_num(parsed, "_ShadowPostAO", default=0.0) < 0.5)
        else 0.0
    )

    # Normal map
    use_bump_default = 1.0 if "_BumpMap" in parsed["textures"] else 0.0
    use_bump = _get_num(parsed, "_UseBumpMap", default=use_bump_default) >= 0.5
    normal_strength = max(0.0, _get_num(parsed, "_BumpScale", default=1.0)) if use_bump else 0.0

    # PBR / Reflection
    if _get_num(parsed, "_UseReflection", default=0.0) >= 0.5:
        metallic_val = _clamp01(_get_num(parsed, "_Metallic", default=0.0))
        roughness_val = 1.0 - _clamp01(_get_num(parsed, "_Smoothness", default=1.0))
    else:
        metallic_val = 0.0
        roughness_val = 0.5

    # Rim lighting
    rim_enabled = _get_num(parsed, "_UseRim", default=0.0) >= 0.5
    rim_col_lin = _get_color_linear(
        parsed, "_RimColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    if rim_enabled:
        rim_strength = rim_col_lin[3] if rim_col_lin[3] > 0.0 else 1.0
        rim_width = _clamp01(1.0 - _get_num(parsed, "_RimBorder", default=0.5))
        rim_sharp = _clamp01(1.0 - _get_num(parsed, "_RimBlur", default=0.1))
        rim_lmask = _clamp01(_get_num(parsed, "_RimEnableLighting", default=1.0))
    else:
        rim_strength = 0.0
        rim_width = 0.5
        rim_sharp = 0.25
        rim_lmask = 0.0

    # Emission
    em_enabled = _get_num(parsed, "_UseEmission", default=0.0) >= 0.5
    em_color_lin = _get_color_linear(
        parsed, "_EmissionColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    em_strength = (
        max(0.0, _get_num(parsed, "_EmissionBlend", default=1.0) * em_color_lin[3])
        if em_enabled
        else 0.0
    )

    textures = {}
    if "_MainTex" in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
    if use_bump and "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")
    if em_enabled and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")
    if matcap_enabled and mc_tex_key in parsed["textures"]:
        textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_tex_key], f"T_{mi_name}_MatCap")

    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=is_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=ue_mode,
        pbr_mix=pbr_mix,
        metallic_val=metallic_val,
        roughness_val=roughness_val,
        normal_strength=normal_strength,
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=shadow_strength,
        use_pre_step_ao=use_pre_step_ao,
        ao_min=ao_min,
        ao_max=ao_max,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=shadow_border_col_lin,
        shadow_2nd_strength=shadow_2nd_strength,
        shadow_2nd_border=shadow_2nd_border,
        shadow_2nd_blur=shadow_2nd_blur,
        shadow_2nd_col_lin=shadow_2nd_col_lin,
        shadow_3rd_strength=shadow_3rd_strength,
        shadow_3rd_border=shadow_3rd_border,
        shadow_3rd_blur=shadow_3rd_blur,
        shadow_3rd_col_lin=shadow_3rd_col_lin,
        rim_strength=rim_strength,
        rim_width=rim_width,
        rim_sharp=rim_sharp,
        rim_lmask=rim_lmask,
        rim_col_lin=rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=mc_mul,
        mc_rep=mc_rep,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


def _convert_uts(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert UTS2 / UTS3 (Unity-Chan Toon Shader) `.mat` dict into (ue5_mi_spec, outline_spec, warnings)."""
    warnings: List[str] = []
    shader_path = (parsed.get("shader", {}).get("path") or "").lower()
    render_type = parsed.get("tags", {}).get("RenderType", "")

    base_col_key = "_BaseColor" if "_BaseColor" in parsed["colors"] else "_Color"
    base_col = _get_color_linear(parsed, base_col_key, (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)
    opacity = _clamp01(base_col[3] + _get_num(parsed, "_Tweak_transparency", default=0.0))

    # Unsupported feature warnings
    shade_tex_hits = [k for k in ("_1st_ShadeMap", "_2nd_ShadeMap") if k in parsed["textures"]]
    if shade_tex_hits:
        warnings.append(
            f"{mi_name}: UTS separate shade albedo texture(s) ({', '.join(shade_tex_hits)}) detected; "
            f"M_CrossShade_Surface tints BaseColor with RGB ShadowColor/Shadow2ndColor instead."
        )
    if _get_num(parsed, "_Is_OutlineTex", default=0.0) >= 0.5 or "_OutlineTex" in parsed["textures"]:
        warnings.append(
            f"{mi_name}: UTS outline texture (_OutlineTex) detected; M_CrossShade_Outline uses solid/base-tinted color."
        )

    # Outlines: UTS _Outline_Width is in millimeters (width_cm = _Outline_Width * 0.1)
    no_outline_shader = "tooncolor_" in shader_path or "nooutline" in shader_path
    raw_ol_width_mm = _get_num(parsed, "_Outline_Width", default=0.0)
    outline_spec: Optional[Dict[str, Any]] = None
    if not no_outline_shader and raw_ol_width_mm > 0.0:
        ol_col_lin = _get_color_linear(
            parsed, "_Outline_Color", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
        tint_mix = 1.0 if _get_num(parsed, "_Is_BlendBaseColor", default=0.0) >= 0.5 else 0.0
        outline_spec = {
            "width": round(max(0.0, raw_ol_width_mm * 0.1), 5),
            "color_linear": ol_col_lin,
            "tint_mix": tint_mix,
            "emission": 0.0,
        }

    # MatCap
    matcap_enabled = _get_num(parsed, "_MatCap", default=0.0) >= 0.5
    mc_col_lin = _get_color_linear(
        parsed, "_MatCapColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    mc_add = 0.0
    mc_mul = 0.0
    if matcap_enabled:
        if _get_num(parsed, "_Is_BlendAddToMatCap", default=1.0) >= 0.5:
            mc_add = 1.0
        else:
            mc_mul = 1.0

    mc_tex_key = (
        "_MatCap_Sampler"
        if "_MatCap_Sampler" in parsed["textures"]
        else ("_MatCapTex" if "_MatCapTex" in parsed["textures"] else "_MatCap")
    )
    base_tex_key = "_BaseMap" if "_BaseMap" in parsed["textures"] else "_MainTex"

    # Translucent / TransClipping -> Visor
    keywords = set(parsed.get("keywords", []))
    raw_clipping = _get_num(parsed, "_ClippingMode", default=0.0)
    clipping_mode = int(round(raw_clipping))
    is_translucent = (
        _get_num(parsed, "_TransparentEnabled", default=0.0) >= 0.5
        or clipping_mode == 2
        or render_type.lower() == "transparent"
        or "transclipping" in shader_path
    )
    if is_translucent:
        textures: Dict[str, str] = {}
        if base_tex_key in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"][base_tex_key], f"T_{mi_name}_Bc")
        if matcap_enabled and mc_tex_key in parsed["textures"]:
            textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_tex_key], f"T_{mi_name}_MatCap")
        spec = _build_visor_spec(
            textures=textures,
            opacity=opacity,
            matcap_add_to_light=1.0 if matcap_enabled else 0.0,
            tint_linear=base_col,
        )
        return spec, outline_spec, warnings

    # Opaque surface shading (MultilayerMath = 1)
    shadow_col_lin = _get_color_linear(
        parsed, "_1st_ShadeColor", (0.75, 0.75, 0.75, 1.0), convert_srgb=convert_srgb_colors
    )
    shadow_border = _get_num(parsed, "_BaseColor_Step", "_1st_ShadeColor_Step", default=0.5)
    shadow_blur = _get_num(parsed, "_BaseShade_Feather", "_1st_ShadeColor_Feather", default=0.0001)
    shadow_strength = 1.0
    shadow_border_col_lin = [0.0, 0.0, 0.0, 1.0]

    shadow_2nd_border = _get_num(parsed, "_ShadeColor_Step", "_2nd_ShadeColor_Step", default=0.0)
    shadow_2nd_blur = _get_num(parsed, "_1st2nd_Shades_Feather", "_2nd_ShadeColor_Feather", default=0.0001)
    shadow_2nd_col_lin = _get_color_linear(
        parsed, "_2nd_ShadeColor", (0.5, 0.5, 0.5, 1.0), convert_srgb=convert_srgb_colors
    )
    shadow_2nd_strength = 1.0 if shadow_2nd_border > 0.0 else 0.0

    # Normal map
    norm_tex_key = "_NormalMap" if "_NormalMap" in parsed["textures"] else "_BumpMap"
    normal_to_base = _get_num(parsed, "_Is_NormalMapToBase", default=1.0) >= 0.5
    normal_strength = max(0.0, _get_num(parsed, "_BumpScale", default=1.0)) if normal_to_base else 0.0
    if not normal_to_base and norm_tex_key in parsed["textures"]:
        warnings.append(
            f"{mi_name}: UTS _Is_NormalMapToBase=0 disables base normal perturbation; NormalStrength set to 0.0."
        )

    # Rim lighting + UTS Antipodean shadow-side rim
    rim_enabled = _get_num(parsed, "_RimLight", default=0.0) >= 0.5
    rim_col_lin = _get_color_linear(
        parsed, "_RimLightColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    anti_rim_enabled = _get_num(parsed, "_Add_Antipodean_RimLight", default=0.0) >= 0.5
    anti_rim_col_lin = _get_color_linear(
        parsed, "_Ap_RimLightColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    anti_rim_strength = 1.0 if anti_rim_enabled else 0.0
    if rim_enabled:
        rim_strength = 1.0
        rim_width = _clamp01(1.0 - _get_num(parsed, "_RimLight_InsideMask", default=0.0001))
        rim_sharp = (
            1.0
            if _get_num(parsed, "_RimLight_FeatherOff", default=0.0) >= 0.5
            else _clamp01(_get_num(parsed, "_RimLight_Power", default=0.1))
        )
        rim_lmask = _clamp01(_get_num(parsed, "_LightDirection_MaskOn", default=0.0))
    elif anti_rim_enabled:
        rim_strength = 0.0
        rim_width = _clamp01(1.0 - _get_num(parsed, "_RimLight_InsideMask", default=0.0001))
        rim_sharp = (
            1.0
            if _get_num(parsed, "_Ap_RimLight_FeatherOff", default=0.0) >= 0.5
            else _clamp01(_get_num(parsed, "_Ap_RimLight_Power", default=0.1))
        )
        rim_lmask = 0.0
    else:
        rim_strength = 0.0
        rim_width = 0.5
        rim_sharp = 0.25
        rim_lmask = 0.0

    # Emission
    em_col_key = "_Emissive_Color" if "_Emissive_Color" in parsed["colors"] else "_EmissiveColor"
    em_color_lin, em_strength = _extract_hdr_emission(parsed, em_col_key, convert_srgb=convert_srgb_colors)

    textures = {}
    if base_tex_key in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"][base_tex_key], f"T_{mi_name}_Bc")
    if normal_to_base and norm_tex_key in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"][norm_tex_key], f"T_{mi_name}_N")
    em_tex_key = "_Emissive_Tex" if "_Emissive_Tex" in parsed["textures"] else "_EmissionMap"
    if em_strength > 0.0 and em_tex_key in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"][em_tex_key], f"T_{mi_name}_E")
    if matcap_enabled and mc_tex_key in parsed["textures"]:
        textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_tex_key], f"T_{mi_name}_MatCap")

    is_cutout = (
        raw_clipping >= 0.5
        or render_type.lower() == "transparentcutout"
        or "_ALPHATEST_ON" in keywords
    )
    master_role, alpha_cutoff = _resolve_masked_role(
        parsed,
        is_cutout=is_cutout,
        cutoff_keys=("_Clipping_Level", "_Cutoff"),
        cull_keys=("_Cull", "_CullMode"),
    )
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=1,
        pbr_mix=pbr_mix,
        metallic_val=0.0,
        roughness_val=0.5,
        normal_strength=normal_strength,
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=shadow_strength,
        use_pre_step_ao=0.0,
        ao_min=0.0,
        ao_max=1.0,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=shadow_border_col_lin,
        shadow_2nd_strength=shadow_2nd_strength,
        shadow_2nd_border=shadow_2nd_border,
        shadow_2nd_blur=shadow_2nd_blur,
        shadow_2nd_col_lin=shadow_2nd_col_lin,
        rim_strength=rim_strength,
        rim_width=rim_width,
        rim_sharp=rim_sharp,
        rim_lmask=rim_lmask,
        rim_col_lin=rim_col_lin,
        anti_rim_strength=anti_rim_strength,
        anti_rim_col_lin=anti_rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=mc_mul,
        mc_rep=0.0,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


def _convert_scss(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert Silent's Cel Shading Shader (SCSS Lightramp & Crosstone) `.mat` dict."""
    warnings: List[str] = []
    shader_path = (parsed.get("shader", {}).get("path") or "").lower()
    keywords = set(parsed.get("keywords", []))
    render_type = parsed.get("tags", {}).get("RenderType", "")

    mode = int(round(_get_num(parsed, "_Mode", default=0.0)))
    base_col = _get_color_linear(parsed, "_Color", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)
    alpha = base_col[3]

    # Unsupported feature warnings
    if _get_num(parsed, "_UseEmissiveAudiolink", default=0.0) >= 0.5 or any("AUDIOLINK" in k for k in keywords):
        warnings.append(
            f"{mi_name}: SCSS AudioLink detected; UE5 runtime has no AudioLink feed (omitted)."
        )
    if _get_num(parsed, "_FurMode", default=0.0) >= 0.5:
        warnings.append(
            f"{mi_name}: SCSS Fur mode (_FurMode) detected; geometry fur shells are not reproduced in M_CrossShade_Surface."
        )
    if int(round(_get_num(parsed, "_OutlineCalculationMode", default=0.0))) == 1:
        warnings.append(
            f"{mi_name}: SCSS ClipSpace outline mode (_OutlineCalculationMode=1) approximated as fixed world-space width."
        )
    extra_mc = [k for k in ("_Matcap2", "_Matcap3", "_Matcap4") if k in parsed["textures"]]
    if extra_mc:
        warnings.append(
            f"{mi_name}: SCSS extra MatCap layer(s) ({', '.join(extra_mc)}) detected; M_CrossShade_Surface supports 1 MatCap layer."
        )
    if "_EmissionMap2nd" in parsed["textures"]:
        warnings.append(
            f"{mi_name}: SCSS 2nd emission map (_EmissionMap2nd) detected; M_CrossShade_Surface supports 1 emission texture."
        )
    if "_ColorMask" in parsed["textures"]:
        warnings.append(
            f"{mi_name}: SCSS _ColorMask detected; bake tint regions into BaseColor texture if needed."
        )

    # Outlines (lowercase _outline_width is 1:1 cm; _OutlineMode: 0=None, 1=Tinted, 2=Colored)
    outline_mode = int(round(_get_num(parsed, "_OutlineMode", default=0.0)))
    raw_ol_w = _get_num(parsed, "_outline_width", default=0.1)
    outline_spec: Optional[Dict[str, Any]] = None
    if outline_mode >= 1 and raw_ol_w > 0.0:
        ol_col_lin = _get_color_linear(
            parsed, "_outline_color", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
        outline_spec = {
            "width": round(max(0.0, raw_ol_w), 5),
            "color_linear": ol_col_lin,
            "tint_mix": 1.0 if outline_mode == 1 else 0.0,
            "emission": 0.0,
        }

    # MatCap 1
    mc1_str = max(
        0.0,
        _get_num(parsed, "_Matcap1Strength", default=1.0 if "_Matcap1" in parsed["textures"] else 0.0),
    )
    matcap_enabled = "_Matcap1" in parsed["textures"] and mc1_str > 0.0
    mc_col_lin = _get_color_linear(
        parsed, "_Matcap1Tint", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    mc_add = 0.0
    mc_mul = 0.0
    mc_rep = 0.0
    if matcap_enabled:
        mc_blend = int(round(_get_num(parsed, "_Matcap1Blend", default=0.0)))
        if mc_blend == 0:
            mc_add = mc1_str
        elif mc_blend == 1:
            mc_mul = _clamp01(mc1_str)
        else:
            mc_rep = _clamp01(mc1_str)

    # Translucent -> Visor
    is_translucent = mode in (2, 3, 4) or render_type.lower() == "transparent"
    if is_translucent:
        textures: Dict[str, str] = {}
        if "_MainTex" in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
        if matcap_enabled:
            textures["MatCap"] = _tex_asset_stem(parsed["textures"]["_Matcap1"], f"T_{mi_name}_MatCap")
        spec = _build_visor_spec(
            textures=textures,
            opacity=alpha,
            matcap_add_to_light=mc1_str if matcap_enabled else 0.0,
            tint_linear=base_col,
        )
        return spec, outline_spec, warnings

    # Crosstone (Mode 1) vs Lightramp (Mode 0)
    is_crosstone = (
        _has_num(parsed, "_CrosstoneToneSeparation", "_1st_ShadeColor_Step")
        or "_1st_ShadeColor" in parsed["colors"]
        or "crosstone" in shader_path
    )
    textures = {}
    if "_MainTex" in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
    if "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")

    if is_crosstone:
        ue_mode = 1
        shadow_col_lin = _get_color_linear(
            parsed, "_1st_ShadeColor", (0.7, 0.7, 0.8, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_border = _get_num(parsed, "_1st_ShadeColor_Step", default=0.5)
        shadow_blur = _get_num(parsed, "_1st_ShadeColor_Feather", default=0.01)
        shadow_strength = 1.0
        shadow_border_col_lin = _get_color_linear(
            parsed, "_ShadowBorderColor", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_2nd_border = _get_num(parsed, "_2nd_ShadeColor_Step", default=0.0)
        shadow_2nd_blur = _get_num(parsed, "_2nd_ShadeColor_Feather", default=0.01)
        shadow_2nd_col_lin = _get_color_linear(
            parsed, "_2nd_ShadeColor", (0.4, 0.4, 0.55, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_2nd_strength = 1.0 if shadow_2nd_border > 0.0 else 0.0
        ramp_offset = 0.0
    else:
        ue_mode = 0
        if "_Ramp" in parsed["textures"]:
            textures["RampTex"] = _tex_asset_stem(parsed["textures"]["_Ramp"], f"T_{mi_name}_Ramp")
        ramp_offset = _get_num(parsed, "_ShadowLift", default=0.0)
        shadow_strength = _get_num(parsed, "_Shadow", default=0.5)
        shadow_col_lin = _get_color_linear(
            parsed, "_ShadowMaskColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_border = 0.5
        shadow_blur = 0.1
        shadow_border_col_lin = [0.0, 0.0, 0.0, 1.0]
        shadow_2nd_border = 0.0
        shadow_2nd_blur = 0.1
        shadow_2nd_col_lin = [0.0, 0.0, 0.0, 1.0]
        shadow_2nd_strength = 0.0

    # Rim lighting (NOTE: SCSS _FresnelWidth = Strength, _FresnelStrength = Softness)
    use_fresnel = int(round(_get_num(parsed, "_UseFresnel", default=0.0)))
    rim_col_lin = _get_color_linear(
        parsed, "_FresnelTint", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    if use_fresnel >= 1:
        rim_strength = max(0.0, _get_num(parsed, "_FresnelWidth", default=0.5))
        rim_width = 0.5
        rim_sharp = _clamp01(1.0 - _get_num(parsed, "_FresnelStrength", default=0.5))
        rim_lmask = (
            1.0
            if (use_fresnel == 1 or _get_num(parsed, "_UseFresnelLightMask", default=0.0) >= 0.5)
            else 0.0
        )
    else:
        rim_strength = 0.0
        rim_width = 0.5
        rim_sharp = 0.25
        rim_lmask = 0.0

    # Specular / PBR
    spec_type = int(round(_get_num(parsed, "_SpecularType", default=0.0)))
    if spec_type > 0:
        metallic_val = _clamp01(_get_num(parsed, "_Metallic", default=0.0))
        roughness_val = 1.0 - _clamp01(_get_num(parsed, "_Smoothness", default=0.5))
    else:
        metallic_val = 0.0
        roughness_val = 0.5

    # Emission
    em_color_lin, em_strength = _extract_hdr_emission(parsed, "_EmissionColor", convert_srgb=convert_srgb_colors)
    if "_EMISSION" in keywords and em_strength <= 0.0 and "_EmissionMap" in parsed["textures"]:
        em_color_lin, em_strength = [1.0, 1.0, 1.0, 1.0], 1.0
    if em_strength > 0.0 and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")
    if matcap_enabled:
        textures["MatCap"] = _tex_asset_stem(parsed["textures"]["_Matcap1"], f"T_{mi_name}_MatCap")

    is_cutout = (
        mode == 1
        or render_type.lower() == "transparentcutout"
        or "_ALPHATEST_ON" in keywords
    )
    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=is_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=ue_mode,
        pbr_mix=pbr_mix,
        metallic_val=metallic_val,
        roughness_val=roughness_val,
        normal_strength=max(0.0, _get_num(parsed, "_BumpScale", default=1.0)),
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=shadow_strength,
        use_pre_step_ao=0.0,
        ao_min=0.0,
        ao_max=1.0,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=shadow_border_col_lin,
        shadow_2nd_strength=shadow_2nd_strength,
        shadow_2nd_border=shadow_2nd_border,
        shadow_2nd_blur=shadow_2nd_blur,
        shadow_2nd_col_lin=shadow_2nd_col_lin,
        ramp_offset=ramp_offset,
        rim_strength=rim_strength,
        rim_width=rim_width,
        rim_sharp=rim_sharp,
        rim_lmask=rim_lmask,
        rim_col_lin=rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=mc_mul,
        mc_rep=mc_rep,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


def _convert_mochie(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert Mochie Uber Shader or Mochie Standard `.mat` dict."""
    warnings: List[str] = []
    shader_path = (parsed.get("shader", {}).get("path") or "").lower()
    keywords = set(parsed.get("keywords", []))
    render_type = parsed.get("tags", {}).get("RenderType", "")
    all_tex_keys = set(parsed.get("textures", {}).keys()) | set(parsed.get("declared_textures", []))

    is_mochie_standard = (
        ("mochie" in shader_path and "standard" in shader_path)
        or _has_num(
            parsed,
            "_PrimaryWorkflow",
            "_SmoothnessToggle",
            "_RoughnessStrength",
            "_MetallicStrength",
            "_PackedRoughnessStrength",
            "_PackedMetallicStrength",
        )
        or "_PackedMap" in all_tex_keys
    )

    base_col = _get_color_linear(parsed, "_Color", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)
    alpha = base_col[3]
    blend_mode = int(round(_get_num(parsed, "_BlendMode", default=0.0)))

    if is_mochie_standard:
        is_translucent = blend_mode >= 2 or render_type.lower() == "transparent"
        if is_translucent:
            textures: Dict[str, str] = {}
            if "_MainTex" in parsed["textures"]:
                textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
            spec = _build_visor_spec(
                textures=textures,
                opacity=alpha,
                matcap_add_to_light=0.0,
                tint_linear=base_col,
                fresnel_strength=0.25,
            )
            return spec, None, warnings

        workflow = int(round(_get_num(parsed, "_PrimaryWorkflow", default=0.0)))
        if workflow == 2:
            warnings.append(
                f"{mi_name}: Mochie Standard Specular workflow (_PrimaryWorkflow=2) approximated as Metallic PBR."
            )
        if workflow == 1:
            metallic_val = _clamp01(_get_num(parsed, "_PackedMetallicStrength", default=1.0))
            raw_r = _clamp01(_get_num(parsed, "_PackedRoughnessStrength", default=1.0))
        else:
            metallic_val = _clamp01(_get_num(parsed, "_MetallicStrength", "_Metallic", default=0.0))
            raw_r = _clamp01(_get_num(parsed, "_RoughnessStrength", default=0.5))
        smooth_toggle = 1.0 if _get_num(parsed, "_SmoothnessToggle", default=0.0) >= 0.5 else 0.0
        roughness_val = _clamp01(abs(smooth_toggle - raw_r))

        norm_key = "_NormalMap" if "_NormalMap" in parsed["textures"] else "_BumpMap"
        normal_strength = max(0.0, _get_num(parsed, "_NormalStrength", "_BumpScale", default=1.0))

        em_color_lin, em_strength = _extract_hdr_emission(parsed, "_EmissionColor", convert_srgb=convert_srgb_colors)
        if _has_num(parsed, "_EmissionStrength") and em_strength > 0.0:
            em_strength = max(0.0, _get_num(parsed, "_EmissionStrength", default=1.0))
        elif "_EMISSION" in keywords and em_strength <= 0.0 and "_EmissionMap" in parsed["textures"]:
            em_color_lin, em_strength = [1.0, 1.0, 1.0, 1.0], 1.0

        textures = {}
        if "_MainTex" in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
        if norm_key in parsed["textures"]:
            textures["N"] = _tex_asset_stem(parsed["textures"][norm_key], f"T_{mi_name}_N")
        if em_strength > 0.0 and "_EmissionMap" in parsed["textures"]:
            textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")

        is_cutout_std = (
            blend_mode == 1
            or render_type.lower() == "transparentcutout"
            or "_ALPHATEST_ON" in keywords
        )
        master_role_std, alpha_cutoff_std = _resolve_masked_role(parsed, is_cutout=is_cutout_std)
        spec = _build_surface_spec(
            textures=textures,
            ue_mode=6,
            pbr_mix=1.0,
            metallic_val=metallic_val,
            roughness_val=roughness_val,
            normal_strength=normal_strength,
            shadow_border=0.5,
            shadow_blur=0.1,
            shadow_strength=1.0,
            use_pre_step_ao=0.0,
            ao_min=0.0,
            ao_max=1.0,
            em_strength=em_strength,
            base_col=base_col,
            shadow_col_lin=[1.0, 1.0, 1.0, 1.0],
            shadow_border_col_lin=[0.0, 0.0, 0.0, 1.0],
            em_color_lin=em_color_lin,
            master_role=master_role_std,
            alpha_cutoff=alpha_cutoff_std,
        )
        return spec, None, warnings

    # Mochie Uber path
    if _get_num(parsed, "_AudioLinkToggle", default=0.0) >= 0.5:
        warnings.append(
            f"{mi_name}: Mochie Uber AudioLink (_AudioLinkToggle) detected; UE5 runtime has no AudioLink feed (omitted)."
        )
    if _get_num(parsed, "_Refraction", default=0.0) >= 0.5:
        warnings.append(
            f"{mi_name}: Mochie Uber Refraction (_Refraction) detected; use M_CrossShade_Visor MatCap+Fresnel instead."
        )
    if int(round(_get_num(parsed, "_PBRWorkflow", default=0.0))) in (1, 2):
        warnings.append(
            f"{mi_name}: Mochie Uber Specular/Packed PBR workflow (_PBRWorkflow={int(round(_get_num(parsed, '_PBRWorkflow')))}) "
            f"approximated as Metallic/Roughness PBR."
        )

    # Outlines (width_cm = _OutlineThicc * _OutlineMult)
    is_outline_shader = "outline" in shader_path
    thicc = _get_num(parsed, "_OutlineThicc", default=0.1 if is_outline_shader else 0.0)
    mult = _get_num(parsed, "_OutlineMult", default=1.0)
    outlines_enabled = (is_outline_shader and thicc > 0.0) or (_has_num(parsed, "_OutlineThicc") and thicc > 0.0)
    outline_spec: Optional[Dict[str, Any]] = None
    if outlines_enabled:
        ol_col_lin = _get_color_linear(
            parsed, "_OutlineCol", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
        )
        outline_spec = {
            "width": round(max(0.0, thicc * mult), 5),
            "color_linear": ol_col_lin,
            "tint_mix": 1.0 if _get_num(parsed, "_ApplyAlbedoTint", default=0.0) >= 0.5 else 0.0,
            "emission": 1.0 if _get_num(parsed, "_ApplyOutlineEmiss", default=0.0) >= 0.5 else 0.0,
        }

    # MatCap
    matcap_enabled = _get_num(parsed, "_MatcapToggle", default=0.0) >= 0.5
    mc_str = max(0.0, _get_num(parsed, "_MatcapStr", default=1.0)) if matcap_enabled else 0.0
    mc_col_lin = _get_color_linear(
        parsed, "_MatcapColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    mc_add = 0.0
    mc_mul = 0.0
    mc_rep = 0.0
    if matcap_enabled and mc_str > 0.0:
        mc_bmode = int(round(_get_num(parsed, "_MatcapBlending", default=0.0)))
        if mc_bmode == 0:
            mc_add = mc_str
        elif mc_bmode == 1:
            mc_rep = _clamp01(mc_str)
        else:
            mc_mul = _clamp01(mc_str)

    mc_tex_key = "_Matcap" if "_Matcap" in parsed["textures"] else "_MatCap"
    is_translucent = blend_mode in (4, 5) or render_type.lower() == "transparent"
    if is_translucent:
        textures = {}
        if "_MainTex" in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
        if matcap_enabled and mc_tex_key in parsed["textures"]:
            textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_tex_key], f"T_{mi_name}_MatCap")
        spec = _build_visor_spec(
            textures=textures,
            opacity=alpha,
            matcap_add_to_light=mc_str if matcap_enabled else 0.0,
            tint_linear=base_col,
        )
        return spec, outline_spec, warnings

    render_mode = int(round(_get_num(parsed, "_RenderMode", default=1.0)))
    shadow_toggle = _get_num(parsed, "_ShadowToggle", default=0.0) >= 0.5
    shadow_mode = int(round(_get_num(parsed, "_ShadowMode", default=0.0)))

    textures = {}
    if "_MainTex" in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
    if "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")

    ramp_offset = 0.0
    shadow_border = 0.5
    shadow_blur = 0.1
    shadow_strength = 1.0
    shadow_col_lin = [1.0, 1.0, 1.0, 1.0]
    shadow_border_col_lin = [0.0, 0.0, 0.0, 1.0]

    if render_mode == 0:
        ue_mode = 5
    elif shadow_toggle and shadow_mode == 1:
        ue_mode = 0
        if "_ShadowRamp" in parsed["textures"]:
            textures["RampTex"] = _tex_asset_stem(parsed["textures"]["_ShadowRamp"], f"T_{mi_name}_Ramp")
        ramp_offset = _get_num(parsed, "_RampPos", default=0.0)
        shadow_col_lin = _get_color_linear(
            parsed, "_ShadowTint", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_strength = _get_num(parsed, "_ShadowStr", default=1.0)
    elif shadow_toggle and shadow_mode == 0:
        ue_mode = 1
        shadow_col_lin = _get_color_linear(
            parsed, "_ShadowTint", (0.7, 0.7, 0.8, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_border = _clamp01(_get_num(parsed, "_RampPos", default=0.0) * 0.5 + 0.5)
        shadow_blur = max(0.0, _get_num(parsed, "_RampWidth0", default=0.1))
        shadow_strength = _get_num(parsed, "_ShadowStr", default=1.0)
    else:
        ue_mode = 6

    # CRITICAL: in Mochie Uber, _Glossiness IS Roughness directly unless _UseSmoothMap >= 0.5
    metallic_val = _clamp01(_get_num(parsed, "_Metallic", default=0.0))
    raw_gloss = _clamp01(_get_num(parsed, "_Glossiness", default=0.5))
    roughness_val = (1.0 - raw_gloss) if _get_num(parsed, "_UseSmoothMap", default=0.0) >= 0.5 else raw_gloss

    # Rim lighting
    rim_enabled = _get_num(parsed, "_RimLighting", default=0.0) >= 0.5
    rim_col_lin = _get_color_linear(
        parsed, "_RimCol", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    if rim_enabled:
        rim_strength = max(0.0, _get_num(parsed, "_RimStr", default=1.0))
        rim_width = _clamp01(_get_num(parsed, "_RimWidth", default=0.5))
        rim_sharp = _clamp01(1.0 - _get_num(parsed, "_RimEdge", default=0.25) * 2.0)
    else:
        rim_strength = 0.0
        rim_width = 0.5
        rim_sharp = 0.25

    # Emission
    em_enabled = _get_num(parsed, "_EmissionToggle", default=0.0) >= 0.5
    em_color_lin = _get_color_linear(
        parsed, "_EmissionColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    em_strength = max(0.0, _get_num(parsed, "_EmissIntensity", default=1.0)) if em_enabled else 0.0
    if em_enabled and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")
    if matcap_enabled and mc_tex_key in parsed["textures"]:
        textures["MatCap"] = _tex_asset_stem(parsed["textures"][mc_tex_key], f"T_{mi_name}_MatCap")

    is_cutout = (
        blend_mode == 1
        or render_type.lower() == "transparentcutout"
        or "_ALPHATEST_ON" in keywords
    )
    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=is_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=ue_mode,
        pbr_mix=1.0 if ue_mode == 6 else pbr_mix,
        metallic_val=metallic_val,
        roughness_val=roughness_val,
        normal_strength=max(0.0, _get_num(parsed, "_BumpScale", default=1.0)),
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=shadow_strength,
        use_pre_step_ao=0.0,
        ao_min=0.0,
        ao_max=1.0,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=shadow_border_col_lin,
        ramp_offset=ramp_offset,
        rim_strength=rim_strength,
        rim_width=rim_width,
        rim_sharp=rim_sharp,
        rim_lmask=0.0,
        rim_col_lin=rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=mc_mul,
        mc_rep=mc_rep,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


def _convert_standard(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert Unity Built-in Standard or URP Lit `.mat` dict into Realistic PBR / Visor."""
    warnings: List[str] = []
    shader = parsed.get("shader", {})
    shader_guid = (shader.get("guid") or "").lower()
    shader_path = (shader.get("path") or "").lower()
    shader_fid = str(shader.get("fileID") or "")
    keywords = set(parsed.get("keywords", []))
    render_type = parsed.get("tags", {}).get("RenderType", "")
    all_tex_keys = set(parsed.get("textures", {}).keys()) | set(parsed.get("declared_textures", []))

    is_urp = (
        shader_guid in URP_LIT_GUIDS
        or "urp" in shader_path
        or "universal" in shader_path
        or shader_path.endswith("lit.shader")
        or _has_num(parsed, "_Surface", "_Smoothness", "_WorkflowMode")
        or "_BaseMap" in all_tex_keys
        or "_BaseColor" in parsed["colors"]
    )

    if (
        shader_fid == "45"
        or (_has_num(parsed, "_WorkflowMode") and int(round(_get_num(parsed, "_WorkflowMode", default=1.0))) == 0)
        or "_SpecGlossMap" in parsed["textures"]
    ):
        warnings.append(
            f"{mi_name}: Specular workflow detected; approximated as Metallic PBR (ShadingMode=6, PBRMix=1.0)."
        )
    if _get_num(parsed, "_SmoothnessTextureChannel", default=0.0) >= 0.5:
        warnings.append(
            f"{mi_name}: Smoothness stored in Albedo Alpha (_SmoothnessTextureChannel=1); "
            f"extract Albedo alpha with `python tools/pack_mro.py --smoothness <albedo.png> --smoothness-channel a` "
            f"and set `UseMRO = 1.0`."
        )

    base_col_key = "_BaseColor" if "_BaseColor" in parsed["colors"] else "_Color"
    base_col = _get_color_linear(parsed, base_col_key, (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)
    alpha = base_col[3]
    base_tex_key = "_BaseMap" if "_BaseMap" in parsed["textures"] else "_MainTex"

    mode = int(round(_get_num(parsed, "_Mode", default=0.0)))
    surface = _get_num(parsed, "_Surface", default=0.0)
    is_translucent = mode >= 2 or surface >= 0.5 or render_type.lower() == "transparent"
    if is_translucent:
        textures: Dict[str, str] = {}
        if base_tex_key in parsed["textures"]:
            textures["Bc"] = _tex_asset_stem(parsed["textures"][base_tex_key], f"T_{mi_name}_Bc")
        spec = _build_visor_spec(
            textures=textures,
            opacity=alpha,
            matcap_add_to_light=0.0,
            tint_linear=base_col,
            fresnel_strength=0.25,
        )
        return spec, None, warnings

    metallic_val = _clamp01(_get_num(parsed, "_Metallic", default=0.0))
    if is_urp and _has_num(parsed, "_Smoothness"):
        roughness_val = 1.0 - _clamp01(_get_num(parsed, "_Smoothness", default=0.5))
    elif "_MetallicGlossMap" in parsed["textures"] and _has_num(parsed, "_GlossMapScale"):
        roughness_val = 1.0 - _clamp01(_get_num(parsed, "_GlossMapScale", default=1.0))
    else:
        roughness_val = 1.0 - _clamp01(_get_num(parsed, "_Glossiness", "_Smoothness", default=0.5))

    normal_strength = max(0.0, _get_num(parsed, "_BumpScale", default=1.0))

    if is_urp and _get_num(parsed, "_UseEmissionIntensity", default=0.0) >= 0.5 and _has_num(parsed, "_EmissionIntensity"):
        em_color_lin = _get_color_linear(
            parsed, "_EmissionColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
        )
        em_strength = max(0.0, _get_num(parsed, "_EmissionIntensity", default=1.0))
    else:
        em_color_lin, em_strength = _extract_hdr_emission(parsed, "_EmissionColor", convert_srgb=convert_srgb_colors)
        if "_EMISSION" in keywords and em_strength <= 0.0 and "_EmissionMap" in parsed["textures"]:
            em_color_lin, em_strength = [1.0, 1.0, 1.0, 1.0], 1.0

    textures = {}
    if base_tex_key in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"][base_tex_key], f"T_{mi_name}_Bc")
    if "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")
    if em_strength > 0.0 and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")

    is_cutout = (
        mode == 1
        or _get_num(parsed, "_AlphaClip", default=0.0) >= 0.5
        or "_ALPHATEST_ON" in keywords
        or render_type.lower() == "transparentcutout"
    )
    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=is_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=6,
        pbr_mix=1.0,
        metallic_val=metallic_val,
        roughness_val=roughness_val,
        normal_strength=normal_strength,
        shadow_border=0.5,
        shadow_blur=0.1,
        shadow_strength=1.0,
        use_pre_step_ao=0.0,
        ao_min=0.0,
        ao_max=1.0,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=[1.0, 1.0, 1.0, 1.0],
        shadow_border_col_lin=[0.0, 0.0, 0.0, 1.0],
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, None, warnings


def _convert_xstoon(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Lightweight converter for Xiexe's XSToon 3.0 `.mat` files."""
    warnings: List[str] = []
    base_col = _get_color_linear(parsed, "_Color", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)

    outline_spec: Optional[Dict[str, Any]] = None
    ol_w = _get_num(parsed, "_OutlineWidth", default=0.0)
    if ol_w > 0.0:
        outline_spec = {
            "width": round(ol_w, 5),
            "color_linear": _get_color_linear(
                parsed, "_OutlineColor", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
            ),
            "tint_mix": round(_clamp01(_get_num(parsed, "_OutlineAlbedoTint", default=0.0)), 4),
            "emission": round(max(0.0, _get_num(parsed, "_OutlineLighting", default=0.0)), 4),
        }

    shadow_type = int(round(_get_num(parsed, "_ShadowType", default=0.0)))
    textures: Dict[str, str] = {}
    if "_MainTex" in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
    if "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")

    if shadow_type == 0:
        ue_mode = 0
        if "_Ramp" in parsed["textures"]:
            textures["RampTex"] = _tex_asset_stem(parsed["textures"]["_Ramp"], f"T_{mi_name}_Ramp")
        shadow_col_lin = [1.0, 1.0, 1.0, 1.0]
        shadow_border = 0.5
        shadow_blur = 0.1
    else:
        ue_mode = 1
        if shadow_type == 1:
            warnings.append(
                f"{mi_name}: XSToon ShadeMap (_ShadowType=1) approximated as MultilayerMath (ShadingMode=1)."
            )
        shadow_col_lin = _get_color_linear(
            parsed, "_ShadowColor", (0.7, 0.7, 0.8, 1.0), convert_srgb=convert_srgb_colors
        )
        shadow_border = _get_num(parsed, "_ShadowRange", default=0.5)
        shadow_blur = _clamp01(1.0 - _get_num(parsed, "_ShadowSharpness", default=0.5))

    rim_strength = max(0.0, _get_num(parsed, "_RimIntensity", default=0.0))
    rim_col_lin = _get_color_linear(
        parsed, "_RimColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    rim_width = _clamp01(_get_num(parsed, "_RimRange", default=0.5))
    rim_sharp = _clamp01(_get_num(parsed, "_RimSharpness", default=0.25))

    matcap_enabled = "_Matcap" in parsed["textures"]
    mc_add = max(0.0, _get_num(parsed, "_MatcapStrength", default=1.0)) if matcap_enabled else 0.0
    mc_col_lin = _get_color_linear(
        parsed, "_MatcapTint", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    if matcap_enabled:
        textures["MatCap"] = _tex_asset_stem(parsed["textures"]["_Matcap"], f"T_{mi_name}_MatCap")

    em_color_lin, em_strength = _extract_hdr_emission(parsed, "_EmissionColor", convert_srgb=convert_srgb_colors)
    if em_strength > 0.0 and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")

    xs_keywords = set(parsed.get("keywords", []))
    xs_render_type = parsed.get("tags", {}).get("RenderType", "")
    xs_cutout = (
        int(round(_get_num(parsed, "_Mode", default=0.0))) == 1
        or xs_render_type.lower() == "transparentcutout"
        or "_ALPHATEST_ON" in xs_keywords
    )
    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=xs_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=ue_mode,
        pbr_mix=pbr_mix,
        metallic_val=0.0,
        roughness_val=0.5,
        normal_strength=max(0.0, _get_num(parsed, "_BumpScale", default=1.0)),
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=1.0,
        use_pre_step_ao=0.0,
        ao_min=0.0,
        ao_max=1.0,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=[0.0, 0.0, 0.0, 1.0],
        rim_strength=rim_strength,
        rim_width=rim_width,
        rim_sharp=rim_sharp,
        rim_lmask=0.0,
        rim_col_lin=rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=0.0,
        mc_rep=0.0,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


def _convert_arktoon(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Lightweight converter for Arktoon `.mat` files."""
    warnings: List[str] = []
    base_col = _get_color_linear(parsed, "_Color", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors)

    outline_spec: Optional[Dict[str, Any]] = None
    if _get_num(parsed, "_UseOutline", default=0.0) >= 0.5:
        outline_spec = {
            "width": round(max(0.0, _get_num(parsed, "_OutlineWidth", default=0.1)), 5),
            "color_linear": _get_color_linear(
                parsed, "_OutlineColor", (0.0, 0.0, 0.0, 1.0), convert_srgb=convert_srgb_colors
            ),
            "tint_mix": round(_clamp01(_get_num(parsed, "_OutlineTextureColorRate", default=0.0)), 4),
            "emission": 0.0,
        }

    shadow_border = _get_num(parsed, "_Shadowborder", default=0.5)
    shadow_blur = _get_num(parsed, "_ShadowborderBlur", default=0.05)
    shadow_strength = _get_num(parsed, "_ShadowStrength", default=1.0)
    shadow_col_lin = _get_color_linear(
        parsed, "_ShadowColor", (0.7, 0.7, 0.8, 1.0), convert_srgb=convert_srgb_colors
    )
    custom_2nd = _get_num(parsed, "_CustomShadow2nd", default=0.0) >= 0.5
    shadow_2nd_border = _get_num(parsed, "_ShadowPlanB2border", default=0.0)
    shadow_2nd_blur = _get_num(parsed, "_ShadowPlanB2borderBlur", default=0.05)
    shadow_2nd_col_lin = _get_color_linear(
        parsed, "_ShadowPlanB2Color", (0.45, 0.45, 0.55, 1.0), convert_srgb=convert_srgb_colors
    )
    shadow_2nd_strength = 1.0 if custom_2nd else 0.0

    rim_enabled = _get_num(parsed, "_UseRim", default=0.0) >= 0.5
    rim_col_lin = _get_color_linear(
        parsed, "_RimColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    rim_strength = max(0.0, _get_num(parsed, "_RimBlend", default=1.0)) if rim_enabled else 0.0

    matcap_enabled = _get_num(parsed, "_UseMatcap", default=0.0) >= 0.5 and "_MatcapTexture" in parsed["textures"]
    mc_col_lin = _get_color_linear(
        parsed, "_MatcapColor", (1.0, 1.0, 1.0, 1.0), convert_srgb=convert_srgb_colors
    )
    mc_add = max(0.0, _get_num(parsed, "_MatcapBlend", default=1.0)) if matcap_enabled else 0.0

    em_color_lin, em_strength = _extract_hdr_emission(parsed, "_EmissionColor", convert_srgb=convert_srgb_colors)

    textures: Dict[str, str] = {}
    if "_MainTex" in parsed["textures"]:
        textures["Bc"] = _tex_asset_stem(parsed["textures"]["_MainTex"], f"T_{mi_name}_Bc")
    if "_BumpMap" in parsed["textures"]:
        textures["N"] = _tex_asset_stem(parsed["textures"]["_BumpMap"], f"T_{mi_name}_N")
    if em_strength > 0.0 and "_EmissionMap" in parsed["textures"]:
        textures["E"] = _tex_asset_stem(parsed["textures"]["_EmissionMap"], f"T_{mi_name}_E")
    if matcap_enabled:
        textures["MatCap"] = _tex_asset_stem(parsed["textures"]["_MatcapTexture"], f"T_{mi_name}_MatCap")

    ark_keywords = set(parsed.get("keywords", []))
    ark_render_type = parsed.get("tags", {}).get("RenderType", "")
    ark_cutout = (
        int(round(_get_num(parsed, "_Mode", default=0.0))) == 1
        or ark_render_type.lower() == "transparentcutout"
        or "_ALPHATEST_ON" in ark_keywords
    )
    master_role, alpha_cutoff = _resolve_masked_role(parsed, is_cutout=ark_cutout)
    spec = _build_surface_spec(
        textures=textures,
        ue_mode=1,
        pbr_mix=pbr_mix,
        metallic_val=0.0,
        roughness_val=0.5,
        normal_strength=max(0.0, _get_num(parsed, "_BumpScale", default=1.0)),
        shadow_border=shadow_border,
        shadow_blur=shadow_blur,
        shadow_strength=shadow_strength,
        use_pre_step_ao=0.0,
        ao_min=0.0,
        ao_max=1.0,
        em_strength=em_strength,
        base_col=base_col,
        shadow_col_lin=shadow_col_lin,
        shadow_border_col_lin=[0.0, 0.0, 0.0, 1.0],
        shadow_2nd_strength=shadow_2nd_strength,
        shadow_2nd_border=shadow_2nd_border,
        shadow_2nd_blur=shadow_2nd_blur,
        shadow_2nd_col_lin=shadow_2nd_col_lin,
        rim_strength=rim_strength,
        rim_width=0.5,
        rim_sharp=0.25,
        rim_lmask=0.0,
        rim_col_lin=rim_col_lin,
        matcap_enabled=matcap_enabled,
        mc_add=mc_add,
        mc_mul=0.0,
        mc_rep=0.0,
        mc_col_lin=mc_col_lin,
        em_color_lin=em_color_lin,
        master_role=master_role,
        alpha_cutoff=alpha_cutoff,
    )
    return spec, outline_spec, warnings


_PACK_MRO_MOD: Optional[Any] = None


def _load_pack_mro_module() -> Any:
    """Lazily load sibling tools/pack_mro.py without requiring package installation."""
    global _PACK_MRO_MOD
    if _PACK_MRO_MOD is not None:
        return _PACK_MRO_MOD
    pack_path = Path(__file__).resolve().with_name("pack_mro.py")
    spec = importlib.util.spec_from_file_location("crossshade_pack_mro", pack_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load sibling pack_mro module from {pack_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _PACK_MRO_MOD = mod
    return mod


def _resolve_unity_texture_file(
    tex_entry: Optional[Dict[str, Any]], unity_project: Optional[Path]
) -> Optional[Path]:
    if not tex_entry or unity_project is None:
        return None
    rel = tex_entry.get("path", "")
    if not rel or rel.startswith("UNKNOWN:"):
        return None
    candidate = unity_project / rel
    return candidate if candidate.is_file() else None


def _collect_texture_imports_for_material(
    parsed: Dict[str, Any],
    spec: Dict[str, Any],
    unity_project: Optional[Path],
    imports_by_asset: Dict[str, Dict[str, Any]],
) -> bool:
    """Populate `textures_to_import` entries for resolved textures bound on `spec`.

    Returns True when a bound normal map (`N`) was resolved on disk and scheduled
    for automatic OpenGL->DirectX green-channel flipping (`flip_green_channel: True`).
    """
    if unity_project is None:
        return False

    stem_to_path: Dict[str, Path] = {}
    for tex_info in parsed.get("textures", {}).values():
        resolved_file = _resolve_unity_texture_file(tex_info, unity_project)
        if resolved_file is not None:
            stem = _tex_asset_stem(tex_info, "")
            if stem and stem not in stem_to_path:
                stem_to_path[stem] = resolved_file

    normal_auto_flipped = False
    for ue_param, asset_name in spec.get("textures", {}).items():
        src_file = stem_to_path.get(asset_name)
        if src_file is None:
            continue
        if ue_param == "N":
            normal_auto_flipped = True
        if asset_name in imports_by_asset:
            continue
        if ue_param == "N":
            imports_by_asset[asset_name] = {
                "source": src_file.as_posix(),
                "asset_name": asset_name,
                "compression": "TC_NORMALMAP",
                "srgb": False,
                "lod_group": "TEXTUREGROUP_CHARACTER",
                "flip_green_channel": True,
            }
        elif ue_param in ("RampTex", "MatCap"):
            imports_by_asset[asset_name] = {
                "source": src_file.as_posix(),
                "asset_name": asset_name,
                "compression": "TC_DEFAULT",
                "srgb": True,
                "lod_group": "TEXTUREGROUP_CHARACTER",
                "clamp": True,
            }
        else:
            imports_by_asset[asset_name] = {
                "source": src_file.as_posix(),
                "asset_name": asset_name,
                "compression": "TC_DEFAULT",
                "srgb": True,
                "lod_group": "TEXTUREGROUP_CHARACTER",
            }
    return normal_auto_flipped


def _auto_pack_mro_for_material(
    parsed: Dict[str, Any],
    spec: Dict[str, Any],
    mi_name: str,
    unity_project: Optional[Path],
    pack_textures_dir: Optional[Path],
    imports_by_asset: Dict[str, Dict[str, Any]],
) -> Tuple[bool, List[str]]:
    """Automatically pack resolved Metallic/Roughness/Smoothness/AO/PackedMap textures into MRO PNG.

    Supports Mochie `_PackedMap` (R=AO, G=Rough/Smooth, B=Metal -> swapped to UE5 MRO),
    Unity Standard/URP `_MetallicGlossMap` (R=Metal, A=Smooth), Albedo-Alpha smoothness
    (`_SmoothnessTextureChannel=1`), and separate Metallic/Roughness/Smoothness/AO/ShadowMask maps.
    """
    if (
        unity_project is None
        or pack_textures_dir is None
        or spec.get("master") not in ("surface", "masked")
    ):
        return False, []

    assigned = parsed.get("textures", {})
    metallic: Optional[Tuple[Path, str]] = None
    roughness: Optional[Tuple[Path, str]] = None
    smoothness: Optional[Tuple[Path, str]] = None
    ao: Optional[Tuple[Path, str]] = None

    # 1. Mochie _PackedMap: default R=AO, G=Roughness (or Smoothness if _SmoothnessToggle>=0.5), B=Metallic
    packed_path = _resolve_unity_texture_file(assigned.get("_PackedMap"), unity_project)
    if packed_path is not None:
        metallic = (packed_path, "b")
        ao = (packed_path, "r")
        if _get_num(parsed, "_SmoothnessToggle", default=0.0) >= 0.5:
            smoothness = (packed_path, "g")
        else:
            roughness = (packed_path, "g")

    # 2. Unity Standard / URP _MetallicGlossMap (R=Metallic, A=Smoothness unless Albedo-Alpha)
    albedo_alpha_smooth = _get_num(parsed, "_SmoothnessTextureChannel", default=0.0) >= 0.5
    mg_path = _resolve_unity_texture_file(assigned.get("_MetallicGlossMap"), unity_project)
    if mg_path is not None:
        if metallic is None:
            metallic = (mg_path, "r")
        if not albedo_alpha_smooth and roughness is None and smoothness is None:
            smoothness = (mg_path, "a")

    # 3. Unity Standard / URP Smoothness in Albedo Alpha (_SmoothnessTextureChannel=1)
    if albedo_alpha_smooth and roughness is None and smoothness is None:
        for base_key in ("_BaseMap", "_MainTex"):
            base_path = _resolve_unity_texture_file(assigned.get(base_key), unity_project)
            if base_path is not None:
                smoothness = (base_path, "a")
                break

    # 4. Separate Metallic / Roughness / Smoothness / AO / ShadowMask maps
    if metallic is None:
        for key, ch in (("_MetallicMap", "r"), ("_MetallicMask", "r")):
            p = _resolve_unity_texture_file(assigned.get(key), unity_project)
            if p is not None:
                metallic = (p, ch)
                break
    if roughness is None and smoothness is None:
        for key, ch in (("_RoughnessMap", "r"), ("_RoughnessTex", "r")):
            p = _resolve_unity_texture_file(assigned.get(key), unity_project)
            if p is not None:
                roughness = (p, ch)
                break
    if roughness is None and smoothness is None:
        for key, ch in (("_SmoothnessTex", "r"), ("_SmoothnessMap", "r")):
            p = _resolve_unity_texture_file(assigned.get(key), unity_project)
            if p is not None:
                smoothness = (p, ch)
                break
    if ao is None:
        for key, ch in (
            ("_OcclusionMap", "g"),
            ("_AOMap", "r"),
            ("_LightingAOMaps", "r"),
            ("_ShadowBorderMask", "r"),
            ("_ShadowMask", "r"),
            ("_Set_1st_ShadePosition", "r"),
            ("_ShadowStrengthMask", "r"),
        ):
            p = _resolve_unity_texture_file(assigned.get(key), unity_project)
            if p is not None:
                ao = (p, ch)
                break

    if metallic is None and roughness is None and smoothness is None and ao is None:
        return False, []

    pack_textures_dir.mkdir(parents=True, exist_ok=True)
    mro_asset = f"T_{mi_name}_MRO"
    out_path = pack_textures_dir / f"{mro_asset}.png"
    scalars = spec.get("scalars", {})
    try:
        pack_mod = _load_pack_mro_module()
        pack_mod.pack_mro(
            output=out_path,
            metallic=metallic[0] if metallic else None,
            roughness=roughness[0] if roughness else None,
            smoothness=smoothness[0] if smoothness else None,
            ao=ao[0] if ao else None,
            metallic_channel=metallic[1] if metallic else "r",
            roughness_channel=(
                smoothness[1] if smoothness else (roughness[1] if roughness else "r")
            ),
            ao_channel=ao[1] if ao else "r",
            metallic_default=float(scalars.get("MetallicValue", 0.0)),
            roughness_default=float(scalars.get("RoughnessValue", 0.5)),
            ao_default=1.0,
        )
    except (OSError, ValueError) as exc:
        return False, [
            f"{mi_name}: automatic MRO packing skipped ({exc}); pack manually with tools/pack_mro.py."
        ]

    spec.setdefault("textures", {})["MRO"] = mro_asset
    spec.setdefault("scalars", {})["UseMRO"] = 1.0
    imports_by_asset[mro_asset] = {
        "source": out_path.as_posix(),
        "asset_name": mro_asset,
        "compression": "TC_MASKS",
        "srgb": False,
        "lod_group": "TEXTUREGROUP_CHARACTER",
    }
    return True, []


def convert_mat_to_ue5_spec(
    parsed: Dict[str, Any],
    mi_name: str,
    convert_srgb_colors: bool = True,
    pbr_mix: float = 0.10,
    shader_type: str = "auto",
    *,
    skip_normal_warning: bool = False,
    skip_mro_warning: bool = False,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[str]]:
    """Convert a parsed Unity `.mat` dict into (ue5_mi_spec, optional_outline_spec, warnings).

    `shader_type` may be `'auto'` (default) or an explicit family:
    `'poiyomi'`, `'liltoon'`, `'uts'`, `'scss'`, `'mochie'`, `'standard'`, `'xstoon'`, `'arktoon'`.
    """
    resolved_shader = detect_shader_type(parsed) if shader_type == "auto" else shader_type.lower()
    if resolved_shader not in SUPPORTED_SHADER_FAMILIES:
        raise ValueError(
            f"Unsupported shader_type {shader_type!r}; expected 'auto' or one of {sorted(SUPPORTED_SHADER_FAMILIES)}"
        )

    if resolved_shader == "poiyomi":
        spec, outline_spec, warnings = _convert_poiyomi(parsed, mi_name, convert_srgb_colors, pbr_mix)
    elif resolved_shader == "liltoon":
        spec, outline_spec, warnings = _convert_liltoon(parsed, mi_name, convert_srgb_colors, pbr_mix)
    elif resolved_shader == "uts":
        spec, outline_spec, warnings = _convert_uts(parsed, mi_name, convert_srgb_colors, pbr_mix)
    elif resolved_shader == "scss":
        spec, outline_spec, warnings = _convert_scss(parsed, mi_name, convert_srgb_colors, pbr_mix)
    elif resolved_shader == "mochie":
        spec, outline_spec, warnings = _convert_mochie(parsed, mi_name, convert_srgb_colors, pbr_mix)
    elif resolved_shader == "xstoon":
        spec, outline_spec, warnings = _convert_xstoon(parsed, mi_name, convert_srgb_colors, pbr_mix)
    elif resolved_shader == "arktoon":
        spec, outline_spec, warnings = _convert_arktoon(parsed, mi_name, convert_srgb_colors, pbr_mix)
    else:
        spec, outline_spec, warnings = _convert_standard(parsed, mi_name, convert_srgb_colors)

    _append_universal_texture_notes(
        parsed,
        mi_name,
        warnings,
        skip_normal_warning=skip_normal_warning,
        skip_mro_warning=skip_mro_warning,
    )
    return spec, outline_spec, warnings


def build_presets_from_mat_files(
    mat_paths: Sequence[Path],
    material_dir: str = "/Game/Characters/StylizedHero/Materials",
    texture_dir: str = "/Game/Characters/StylizedHero/Textures",
    prefix: str = "MI_Char_",
    outline_mi_name: Optional[str] = None,
    unity_project: Optional[Path] = None,
    convert_srgb_colors: bool = True,
    outline_units: str = "cm",
    shader_type: str = "auto",
    pack_textures_dir: Optional[Path] = None,
    per_slot_outlines: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Convert a sequence of Unity `.mat` files into (ue5_preset_dict, blender_outline_config_dict)."""
    if outline_units not in ("cm", "m"):
        raise ValueError(f"outline_units must be 'cm' or 'm', got {outline_units!r}")
    if shader_type != "auto" and shader_type.lower() not in SUPPORTED_SHADER_FAMILIES:
        raise ValueError(
            f"Unsupported shader_type {shader_type!r}; expected 'auto' or one of {sorted(SUPPORTED_SHADER_FAMILIES)}"
        )
    guid_map = build_guid_map(unity_project) if unity_project else {}

    materials_out: Dict[str, Any] = {}
    detected_shaders: Dict[str, str] = {}
    outline_slots: Dict[str, Dict[str, Any]] = {}
    outline_specs_by_mi: Dict[str, Dict[str, Any]] = {}
    first_outline_spec: Optional[Dict[str, Any]] = None
    distinct_outline_colors: List[Tuple[str, List[float]]] = []
    imports_by_asset: Dict[str, Dict[str, Any]] = {}
    all_warnings: List[str] = []

    for mat_path in mat_paths:
        text = mat_path.read_text(encoding="utf-8", errors="replace")
        parsed = parse_unity_mat_yaml(text, guid_map=guid_map)
        raw_mat_name = parsed["name"] or mat_path.stem
        base_name = sanitize_asset_name(raw_mat_name)
        candidate_mi = f"{prefix}{base_name}" if prefix and not base_name.startswith(prefix) else base_name
        mi_name = candidate_mi
        if mi_name in materials_out:
            suffix_idx = 2
            while f"{candidate_mi}_{suffix_idx}" in materials_out:
                suffix_idx += 1
            mi_name = f"{candidate_mi}_{suffix_idx}"
            all_warnings.append(
                f"{mi_name}: duplicate sanitized material name for '{raw_mat_name}' "
                f"({mat_path.name}); disambiguated from '{candidate_mi}'."
            )
        if any(ord(ch) > 127 for ch in raw_mat_name.strip()):
            all_warnings.append(
                f"{mi_name}: sanitized non-ASCII material name '{raw_mat_name}' -> '{mi_name}' "
                f"for Unreal Engine ASCII asset path compatibility."
            )
        resolved_shader = detect_shader_type(parsed) if shader_type == "auto" else shader_type.lower()
        detected_shaders[mi_name] = resolved_shader

        spec, outline_spec, mat_warnings = convert_mat_to_ue5_spec(
            parsed,
            mi_name=mi_name,
            convert_srgb_colors=convert_srgb_colors,
            shader_type=resolved_shader,
            skip_normal_warning=True,
            skip_mro_warning=True,
        )

        # Auto-populate textures_to_import (including flip_green_channel: True for resolved normal maps)
        normal_auto_flipped = _collect_texture_imports_for_material(
            parsed, spec, unity_project, imports_by_asset
        )
        # Optional automatic linear MRO packing (incl. Mochie _PackedMap & Albedo-Alpha smoothness)
        mro_packed, pack_warnings = _auto_pack_mro_for_material(
            parsed, spec, mi_name, unity_project, pack_textures_dir, imports_by_asset
        )
        if mro_packed:
            mat_warnings = [
                w for w in mat_warnings if "Smoothness stored in Albedo Alpha" not in w
            ]
        mat_warnings.extend(pack_warnings)
        _append_universal_texture_notes(
            parsed,
            mi_name,
            mat_warnings,
            skip_normal_warning=normal_auto_flipped,
            skip_mro_warning=mro_packed,
        )

        all_warnings.extend(mat_warnings)
        materials_out[mi_name] = spec
        if outline_spec is not None:
            outline_slots[mi_name] = {"width": outline_spec["width"]}
            outline_specs_by_mi[mi_name] = outline_spec
            if first_outline_spec is None:
                first_outline_spec = outline_spec
            col = outline_spec["color_linear"]
            if not any(
                all(abs(a - b) < 1e-3 for a, b in zip(col[:3], prev_col[:3]))
                for _, prev_col in distinct_outline_colors
            ):
                distinct_outline_colors.append((mi_name, col))

    if len(distinct_outline_colors) > 1 and not per_slot_outlines:
        names = ", ".join(n for n, _ in distinct_outline_colors)
        all_warnings.append(
            f"Multiple distinct outline colors detected across ({names}); single-slot outline MI uses "
            f"the first color. Enable OutlineTintMix > 0 or re-run with --per-slot-outlines for per-slot outline MIs."
        )

    resolved_outline_name = outline_mi_name or f"{prefix}Outline"
    if outline_slots and first_outline_spec is not None:
        max_w = max((s["width"] for s in outline_slots.values()), default=0.0)
        for s in outline_slots.values():
            s["weight_r"] = round(s["width"] / max_w, 5) if max_w > 1e-9 else 1.0

        if per_slot_outlines:
            for slot_mi, ol_spec in outline_specs_by_mi.items():
                slot_ol_name = f"{slot_mi}_Outline"
                outline_slots[slot_mi]["outline_material"] = slot_ol_name
                ol_scalars: Dict[str, float] = {}
                if ol_spec["tint_mix"] > 0.0:
                    ol_scalars["OutlineTintMix"] = ol_spec["tint_mix"]
                if ol_spec["emission"] > 0.0:
                    ol_scalars["OutlineEmission"] = ol_spec["emission"]
                ol_textures: Dict[str, str] = {}
                if ol_spec["tint_mix"] > 0.0 and "Bc" in materials_out[slot_mi].get("textures", {}):
                    ol_textures["Bc"] = materials_out[slot_mi]["textures"]["Bc"]
                materials_out[slot_ol_name] = {
                    "master": "outline",
                    "textures": ol_textures,
                    "scalars": ol_scalars,
                    "vectors": {
                        "OutlineColor": ol_spec["color_linear"],
                    },
                }
        else:
            outline_scalars: Dict[str, float] = {}
            if first_outline_spec["tint_mix"] > 0.0:
                outline_scalars["OutlineTintMix"] = first_outline_spec["tint_mix"]
            if first_outline_spec["emission"] > 0.0:
                outline_scalars["OutlineEmission"] = first_outline_spec["emission"]
            materials_out[resolved_outline_name] = {
                "master": "outline",
                "textures": {},
                "scalars": outline_scalars,
                "vectors": {
                    "OutlineColor": first_outline_spec["color_linear"],
                },
            }

    ue5_preset: Dict[str, Any] = {
        "schema_version": 2,
        "description": "Generated from Unity .mat YAML files by CrossShade-UE5 extract_unity_mat_preset.py",
        "material_dir": material_dir.rstrip("/"),
        "texture_dir": texture_dir.rstrip("/"),
        "require_no_virtual_textures": True,
        "masters": {
            "surface": "M_CrossShade_Surface",
            "masked": "M_CrossShade_Masked",
            "outline": "M_CrossShade_Outline",
            "visor": "M_CrossShade_Visor",
        },
        "detected_shaders": detected_shaders,
        "textures_to_import": list(imports_by_asset.values()),
        "materials": materials_out,
    }
    if all_warnings:
        ue5_preset["conversion_warnings"] = all_warnings

    outline_config: Dict[str, Any] = {
        "outline_material_name": resolved_outline_name,
        "width_unit": outline_units,
        "weld_tolerance": 0.01 if outline_units == "cm" else 0.0001,
        "seam_tuck": 0.0,
        "default_width": 0.0,
        "exclude_slots": [],
        "slots": outline_slots,
        "mask_bone_prefixes": ["Eyelid", "EyeLid", "Lip", "Mouth", "Teeth", "Tongue"],
        "bone_mask_min_weight": 0.02,
        "bone_mask_full_weight": 0.14,
        "boundary_mask_slots": [],
        "boundary_hop_ramp": [0.0, 0.0, 0.20, 0.60],
        "write_split_normals": True,
        "write_vertex_color": True,
    }

    return ue5_preset, outline_config


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Convert Unity/VRChat .mat YAML files (Poiyomi, lilToon, UTS2/3, SCSS, Mochie, "
            "Unity Standard / URP Lit) into CrossShade-UE5 material & Blender outline presets."
        )
    )
    parser.add_argument("mat_files", nargs="+", help="One or more Unity .mat YAML file paths.")
    parser.add_argument("--output", required=True, help="Output path for UE5 build_materials.py JSON preset.")
    parser.add_argument(
        "--outline-output",
        default=None,
        help="Optional output path for Blender build_inverted_hull_outline.py JSON config.",
    )
    parser.add_argument(
        "--shader",
        choices=SHADER_CLI_CHOICES,
        default="auto",
        help="Source Unity shader family ('auto' detects per .mat file; default: auto).",
    )
    parser.add_argument(
        "--unity-project",
        default=None,
        help="Optional Unity project root directory to resolve .meta texture GUIDs and populate textures_to_import.",
    )
    parser.add_argument(
        "--pack-textures-dir",
        default=None,
        help=(
            "Optional output directory to automatically pack resolved PBR/AO/PackedMap/Albedo-Alpha "
            "textures into linear UE5 MRO PNGs (requires --unity-project)."
        ),
    )
    parser.add_argument(
        "--per-slot-outlines",
        action="store_true",
        help="Generate a dedicated MI_<Slot>_Outline Material Instance and Blender slot override per outlined material.",
    )
    parser.add_argument(
        "--material-dir",
        default="/Game/Characters/StylizedHero/Materials",
        help="Target UE5 content directory for materials.",
    )
    parser.add_argument(
        "--texture-dir",
        default="/Game/Characters/StylizedHero/Textures",
        help="Target UE5 content directory for textures.",
    )
    parser.add_argument("--prefix", default="MI_Char_", help="Prefix applied to generated Material Instance names.")
    parser.add_argument(
        "--outline-units",
        choices=("cm", "m"),
        default="cm",
        help="Target Blender scene unit scale for outline widths ('cm' for UE5 cm rigs, 'm' for meter-scale rigs).",
    )
    parser.add_argument(
        "--linear-colors",
        action="store_true",
        help="Treat .mat m_Colors as already linear (skip sRGB -> linear conversion).",
    )
    return parser.parse_args(argv)


def _expand_mat_paths(raw_patterns: Sequence[str]) -> Tuple[List[Path], List[str]]:
    """Expand any wildcard patterns (for shells like Windows cmd/PowerShell) into sorted Paths."""
    resolved: List[Path] = []
    missing: List[str] = []
    for raw in raw_patterns:
        if any(ch in raw for ch in ("*", "?", "[")):
            matches = sorted(glob.glob(raw))
            if not matches:
                missing.append(raw)
            else:
                resolved.extend(Path(m) for m in matches)
        else:
            p = Path(raw)
            if not p.is_file():
                missing.append(raw)
            else:
                resolved.append(p)
    return resolved, missing


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    mat_paths, missing = _expand_mat_paths(args.mat_files)
    if missing:
        print(f"Error: missing .mat files: {missing}", file=sys.stderr)
        return 1
    if not mat_paths:
        print("Error: no .mat files provided.", file=sys.stderr)
        return 1

    unity_proj = Path(args.unity_project) if args.unity_project else None
    pack_dir = Path(args.pack_textures_dir) if args.pack_textures_dir else None
    ue5_preset, outline_cfg = build_presets_from_mat_files(
        mat_paths=mat_paths,
        material_dir=args.material_dir,
        texture_dir=args.texture_dir,
        prefix=args.prefix,
        unity_project=unity_proj,
        convert_srgb_colors=not args.linear_colors,
        outline_units=args.outline_units,
        shader_type=args.shader,
        pack_textures_dir=pack_dir,
        per_slot_outlines=args.per_slot_outlines,
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(ue5_preset, indent=2) + "\n", encoding="utf-8")

    if args.outline_output:
        ol_path = Path(args.outline_output)
        ol_path.parent.mkdir(parents=True, exist_ok=True)
        ol_path.write_text(json.dumps(outline_cfg, indent=2) + "\n", encoding="utf-8")

    for warn in ue5_preset.get("conversion_warnings", []):
        print(f"Warning: {warn}", file=sys.stderr)

    detected_summary = ", ".join(
        f"{name}={fam}" for name, fam in ue5_preset.get("detected_shaders", {}).items()
    )
    print(
        f"Converted {len(mat_paths)} .mat file(s) [{detected_summary}] -> "
        f"{len(ue5_preset['materials'])} UE5 Material Instance(s) "
        f"({len(outline_cfg['slots'])} outlined slot(s))."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
