#!/usr/bin/env python3
"""Config-driven Unreal Engine 5 (5.0-5.9) Editor Python builder for CrossShade-UE5 materials.

Supports both Legacy (`MSM_DefaultLit` / `MSM_Unlit`) and native UE 5.7+ Substrate
(`MP_FRONT_MATERIAL` via `SubstrateSlabBSDF` / `SubstrateUnlitBSDF`) graphs via automatic
`r.Substrate` runtime detection or explicit `"material_backend"` preset selection.

Creates four zero-static-switch Master Materials:
  - `M_CrossShade_Surface` (`BLEND_Opaque`):
      Hybrid Deferred PBR + Exposure-Compensated Stylized Shading supporting
      TextureRamp (0), Multilayer Math (1), Wrapped (2), Skin (3), Flat (5),
      Realistic (6), and Cloth (7) modes, full RGB shadow & border colors, 2nd &
      3rd shadow bands, pre-step AO, Rim & Antipodean Rim Lighting, upright Z-up
      spherical MatCap, and Emission — all with 0 static switches.
  - `M_CrossShade_Masked` (`BLEND_Masked`, `TwoSided=True`):
      Same zero-static-switch stylized/PBR shader graph as `M_CrossShade_Surface`,
      extended with `TwoSidedSign` backface normal flipping and per-instance
      `AlphaCutoff` (`(Bc.A - AlphaCutoff) + 0.5 -> OpacityMask`) for cutout
      eyelashes/hair cards (`AlphaCutoff > 0`) and two-sided opaque cloth/capes
      (`AlphaCutoff = 0.0`).
  - `M_CrossShade_Visor` (`BLEND_Translucent`):
      Upright Z-up spherical MatCap glass/visor shader with UE5 top-down V-flip,
      zenith/nadir pole NaN guard, and Fresnel rim highlight.
  - `M_CrossShade_Outline` (`BLEND_Opaque`):
      Backface inverted-hull outline material supporting solid ink, base-color-tinted
      anime ink (`OutlineTintMix`), and emissive neon outlines (`OutlineEmission`)
      for pre-extruded Blender hulls (see `ue5/hlsl/crossshade_outline.hlsl` for the
      optional Material Editor GUI World Position Offset snippet).

Usage (inside Unreal Editor Python):
    UnrealEditor-Cmd.exe MyProject.uproject \
        -ExecutePythonScript="ue5/build_materials.py --config ue5/examples/preset_character_toon.json" \
        -stdout -utf8output -unattended -nop4

The configuration path can also be supplied via the `CROSSSHADE_CONFIG` environment variable.
All pure-Python schema validation and HLSL loading helpers can be imported and tested
outside Unreal Engine without `unreal` present.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import unreal  # type: ignore
except ImportError:
    unreal = None

# Verified built-in UE 5.4 /Engine/ default texture paths (safe across shipping builds)
ENGINE_DEFAULT_TEXTURES: Dict[str, str] = {
    "white": "/Engine/EngineResources/WhiteSquareTexture",
    "black": "/Engine/EngineResources/Black",
    "linear": "/Engine/EngineMaterials/BaseFlattenLinearColor",
    "normal": "/Engine/EngineMaterials/DefaultNormal",
}

ROLE_ALIASES: Dict[str, str] = {
    "toon": "surface",
}

VALID_MATERIAL_BACKENDS: Tuple[str, ...] = ("auto", "legacy", "substrate")

_SURFACE_TEXTURES = {"Bc", "MRO", "N", "E", "RampTex", "MatCap"}
_SURFACE_SCALARS = {
    "ShadingMode",
    "PBRMix",
    "MetallicPBRBoost",
    "UseMRO",
    "MetallicValue",
    "RoughnessValue",
    "MetallicScale",
    "RoughnessScale",
    "NormalStrength",
    "ShadowBorder",
    "ShadowBlur",
    "ShadowStrength",
    "Shadow2ndBorder",
    "Shadow2ndBlur",
    "Shadow2ndStrength",
    "Shadow3rdBorder",
    "Shadow3rdBlur",
    "Shadow3rdStrength",
    "UsePreStepAO",
    "AOShiftMin",
    "AOShiftMax",
    "RampOffset",
    "WrappedWrap",
    "WrappedGradStart",
    "WrappedGradEnd",
    "RimStrength",
    "RimWidth",
    "RimSharpness",
    "RimLightMask",
    "AntiRimStrength",
    "MatCapAdd",
    "MatCapMultiply",
    "MatCapReplace",
    "EmissionStrength",
    "LightColorTintStrength",
    "OverallBrightness",
}
_SURFACE_VECTORS = {
    "TintColor",
    "ShadowColor",
    "ShadowBorderColor",
    "Shadow2ndColor",
    "Shadow3rdColor",
    "RimColor",
    "AntiRimColor",
    "MatCapColor",
    "EmissionColor",
    "FallbackLightDir",
}

MASTER_PARAMETER_SCHEMA: Dict[str, Dict[str, set]] = {
    "surface": {
        "textures": set(_SURFACE_TEXTURES),
        "scalars": set(_SURFACE_SCALARS),
        "vectors": set(_SURFACE_VECTORS),
    },
    "masked": {
        "textures": set(_SURFACE_TEXTURES),
        "scalars": set(_SURFACE_SCALARS) | {"AlphaCutoff"},
        "vectors": set(_SURFACE_VECTORS),
    },
    "outline": {
        "textures": {"Bc"},
        "scalars": {
            "OutlineTintMix",
            "OutlineTintDarken",
            "OutlineEmission",
        },
        "vectors": {"OutlineColor"},
    },
    "visor": {
        "textures": {"Bc", "MatCap"},
        "scalars": {
            "OpacityVal",
            "MatCapAddToLight",
            "FresnelRimStrength",
            "OverallBrightness",
        },
        "vectors": {"TintColor", "FresnelColor"},
    },
}

DEFAULT_MASTER_NAMES: Dict[str, str] = {
    "surface": "M_CrossShade_Surface",
    "masked": "M_CrossShade_Masked",
    "outline": "M_CrossShade_Outline",
    "visor": "M_CrossShade_Visor",
}

# Canonical fallback HLSL snippets (must stay 1:1 with ue5/hlsl/*.hlsl)
FALLBACK_HLSL: Dict[str, str] = {
    "SURFACE_MRO_PBR": """
float useMap = saturate(UseMRO);
float effMetallic = saturate(lerp(MetallicValue, MRO.r * MetallicScale, useMap));
float effRoughness = saturate(lerp(RoughnessValue, MRO.g * RoughnessScale, useMap));
float effAO = saturate(lerp(1.0, MRO.b, useMap));
float isRealistic = (ShadingMode >= 5.5 && ShadingMode < 6.5) ? 1.0 : 0.0;
float effPBR = max(saturate(PBRMix + effMetallic * MetallicPBRBoost), isRealistic);
return float4(effMetallic, effRoughness, effAO, effPBR);
""".strip(),
    "SURFACE_LIGHTMAP": """
float3 N = normalize(WorldNormal);
float atmLen = length(AtmDir);
float3 L = (atmLen > 0.01) ? (AtmDir / atmLen) : normalize(FallbackWorldDir);
float aoDenom = max(AOShiftMax - AOShiftMin, 0.001);
float aoRemap = lerp(1.0, saturate((AO - AOShiftMin) / aoDenom), saturate(UsePreStepAO));
float ndotl = dot(N, L);
float lightMap = saturate(ndotl * 0.5 + 0.5) * aoRemap;
float rampU = clamp(lightMap + RampOffset, 0.002, 0.998);
return float4(rampU, aoRemap, lightMap, ndotl);
""".strip(),
    "SURFACE_ALBEDO": """
float3 baseCol = Bc * TintColor;
float3 mc = MatCapRGB * MatCapColor;
float3 outCol = lerp(baseCol, baseCol * mc, saturate(MatCapMultiply));
outCol = lerp(outCol, mc, saturate(MatCapReplace));
return max(outCol, 0.0);
""".strip(),
    "SURFACE_SHADE": """
float3 N = normalize(WorldNormal);
float3 V = normalize(CameraVec);
float aoRemap = LightData.y;
float lightMap = LightData.z;
float ndotl = LightData.w;

// Compute screen-space derivatives unconditionally (avoid divergent-branch gradient warnings)
float fw = fwidth(lightMap);
float fresnelRaw = 1.0 - saturate(dot(N, V));
float fwRim = fwidth(fresnelRaw);

// Peak-normalized light color tint (stable across orders-of-magnitude light intensity shifts)
float colMax = max(max(AtmCol.r, AtmCol.g), AtmCol.b);
float3 keyTint = (colMax > 0.01)
    ? lerp(float3(1.0, 1.0, 1.0), AtmCol / colMax, saturate(LightColorTintStrength))
    : float3(1.0, 1.0, 1.0);

float sStr = saturate(ShadowStrength);
float3 shadowFloor = lerp(float3(1.0, 1.0, 1.0), ShadowColor, sStr);

// Mode 1: Multilayer Math (full RGB shadow & border lift + optional 2nd & 3rd shadow bands)
float borderMin = saturate(ShadowBorder - ShadowBlur * 0.5);
float borderMax = saturate(ShadowBorder + ShadowBlur * 0.5);
float t1 = saturate(smoothstep(borderMin - fw, borderMax + fw + 0.0001, lightMap));
float3 shadeStep = saturate(float3(t1, t1, t1) + ShadowBorderColor * (t1 * (1.0 - t1)));
float3 shadeMultilayer = lerp(shadowFloor, float3(1.0, 1.0, 1.0), shadeStep);

float b2Min = saturate(Shadow2ndBorder - Shadow2ndBlur * 0.5);
float b2Max = saturate(Shadow2ndBorder + Shadow2ndBlur * 0.5);
float t2 = saturate(smoothstep(b2Min - fw, b2Max + fw + 0.0001, lightMap));
float3 shadeBand2 = lerp(shadeMultilayer, Shadow2ndColor, saturate(Shadow2ndStrength) * sStr);
shadeMultilayer = lerp(shadeBand2, shadeMultilayer, t2);

float b3Min = saturate(Shadow3rdBorder - Shadow3rdBlur * 0.5);
float b3Max = saturate(Shadow3rdBorder + Shadow3rdBlur * 0.5);
float t3 = saturate(smoothstep(b3Min - fw, b3Max + fw + 0.0001, lightMap));
float3 shadeBand3 = lerp(shadeMultilayer, Shadow3rdColor, saturate(Shadow3rdStrength) * sStr);
shadeMultilayer = lerp(shadeBand3, shadeMultilayer, t3);

// Mode 0: TextureRamp (1D/2D ramp texture + optional shadow-end tint)
float rampLum = dot(RampRGB, float3(0.2126, 0.7152, 0.0722));
float3 rampTinted = RampRGB * lerp(ShadowColor, float3(1.0, 1.0, 1.0), saturate(rampLum));
float3 shadeRamp = lerp(float3(1.0, 1.0, 1.0), rampTinted, sStr);

// Mode 2: Wrapped Diffuse (smooth plush/fur/painterly terminator)
float wrapAmt = max(WrappedWrap, 0.0);
float wrapped = saturate((ndotl + wrapAmt) / (1.0 + wrapAmt));
float gStart = saturate(WrappedGradStart);
float gEnd = max(saturate(WrappedGradEnd), gStart + 0.001);
float wrapFactor = smoothstep(gStart, gEnd, wrapped) * aoRemap;
float3 shadeWrapped = lerp(shadowFloor, float3(1.0, 1.0, 1.0), wrapFactor);

// Mode 3: Skin (RGB subsurface wrap: warm scatter shifts R > G > B across the terminator)
float3 skinWrap = float3(wrapAmt + 0.35, wrapAmt + 0.14, wrapAmt);
float3 skinTerm = saturate((ndotl + skinWrap) / (1.0 + skinWrap));
float3 skinFactor = smoothstep(float3(gStart, gStart, gStart), float3(gEnd, gEnd, gEnd), skinTerm) * aoRemap;
float skinBell = saturate(4.0 * skinFactor.g * (1.0 - skinFactor.g));
float3 shadeSkin = lerp(shadowFloor, float3(1.0, 1.0, 1.0), saturate(skinFactor + ShadowBorderColor * (skinBell * 0.25)));

// Mode 7: Cloth (wrapped diffuse + grazing inverse-Fresnel velvet sheen)
float clothSheen = (fresnelRaw * fresnelRaw * fresnelRaw) * saturate(ndotl * 0.5 + 0.5) * aoRemap;
float3 shadeCloth = shadeWrapped + ShadowBorderColor * (clothSheen * 0.45);

// Select active shading curve (0=TextureRamp, 1=MultilayerMath, 2=Wrapped, 3=Skin, 5=Flat, 6=Realistic, 7=Cloth)
float3 shadeFactor = shadeMultilayer;
if (ShadingMode < 0.5)
{
    shadeFactor = shadeRamp;
}
else if (ShadingMode >= 1.5 && ShadingMode < 2.5)
{
    shadeFactor = shadeWrapped;
}
else if (ShadingMode >= 2.5 && ShadingMode < 3.5)
{
    shadeFactor = shadeSkin;
}
else if (ShadingMode >= 4.5 && ShadingMode < 6.5)
{
    shadeFactor = float3(1.0, 1.0, 1.0);
}
else if (ShadingMode >= 6.5)
{
    shadeFactor = shadeCloth;
}

// Hybrid PBR/Stylized diffuse band (goes to 0 when EffPBR == 1.0 in Realistic mode)
float3 stylizedDiffuse = Albedo * shadeFactor * keyTint * OverallBrightness * (1.0 - saturate(EffPBR));

// Rim lighting (light-side/omni + optional UTS Antipodean shadow-side rim)
float rimStart = saturate(1.0 - saturate(RimWidth));
float rimFeather = max((1.0 - saturate(RimSharpness)) * 0.5, 0.001) + fwRim;
float rimMask = smoothstep(rimStart - rimFeather, rimStart + rimFeather, fresnelRaw);
float rimLit = saturate(ndotl * 0.5 + 0.5);
float rimDirMask = lerp(1.0, rimLit, saturate(RimLightMask));
float3 rimContrib = RimColor * (rimMask * rimDirMask * max(RimStrength, 0.0))
                  + AntiRimColor * (rimMask * (1.0 - rimLit) * max(AntiRimStrength, 0.0));

// Additive spherical MatCap reflection highlight
float3 matcapAddContrib = (MatCapRGB * MatCapColor) * (max(MatCapAdd, 0.0) * MatCapA);

// Self-emission
float3 emission = EmissiveTex * EmissionColor * max(EmissionStrength, 0.0);

return max(stylizedDiffuse + rimContrib + matcapAddContrib + emission, 0.0);
""".strip(),
    "MATCAP_UV": """
float3 vv = normalize(V);
float3 vn = normalize(N);
float3 upRef = (abs(vv.z) < 0.999) ? float3(0.0, 0.0, 1.0) : float3(0.0, 1.0, 0.0);
float3 worldViewUp = normalize(upRef - vv * dot(vv, upRef));
float3 worldViewRight = normalize(cross(vv, worldViewUp));
return saturate(float2(dot(worldViewRight, vn) * 0.5 + 0.5, 0.5 - dot(worldViewUp, vn) * 0.5));
""".strip(),
    "VISOR_COMBINE": """
float3 vv = normalize(V);
float3 vn = normalize(N);
float3 baseCol = Bc * TintColor;
float fresnel = pow(1.0 - saturate(dot(vn, vv)), 3.0) * max(FresnelRimStrength, 0.0);
float3 outCol = baseCol * OverallBrightness
              + MatCapRGB * baseCol * max(MatCapAddToLight, 0.0) * MatCapA
              + FresnelColor * fresnel;
return max(outCol, 0.0);
""".strip(),
    "OUTLINE_COLOR": """
float3 tinted = Bc * saturate(OutlineTintDarken);
float3 baseInk = lerp(OutlineColor, tinted, saturate(OutlineTintMix));
return max(baseInk * (1.0 + max(OutlineEmission, 0.0)), 0.0);
""".strip(),
}


def normalize_master_role(role: Any) -> Any:
    if isinstance(role, str):
        return ROLE_ALIASES.get(role, role)
    return role


def extract_hlsl_block(hlsl_text: str, block_name: str) -> str:
    """Extract a named custom-expression block delimited by BEGIN/END markers."""
    pattern = re.compile(
        rf"//\s*BEGIN_CUSTOM_EXPR:{re.escape(block_name)}\s*\n(.*?)\n//\s*END_CUSTOM_EXPR:{re.escape(block_name)}",
        re.DOTALL,
    )
    match = pattern.search(hlsl_text)
    if not match:
        raise ValueError(f"HLSL block '{block_name}' not found")
    return match.group(1).strip()


def load_hlsl_snippets(hlsl_dir: Optional[Path] = None) -> Dict[str, str]:
    """Load Custom HLSL snippets from ue5/hlsl/*.hlsl with canonical fallback."""
    resolved_dir = hlsl_dir or (Path(__file__).resolve().parent / "hlsl")
    snippets = dict(FALLBACK_HLSL)
    mapping = [
        ("crossshade_surface.hlsl", "SURFACE_MRO_PBR"),
        ("crossshade_surface.hlsl", "SURFACE_LIGHTMAP"),
        ("crossshade_surface.hlsl", "SURFACE_ALBEDO"),
        ("crossshade_surface.hlsl", "SURFACE_SHADE"),
        ("crossshade_visor_matcap.hlsl", "MATCAP_UV"),
        ("crossshade_visor_matcap.hlsl", "VISOR_COMBINE"),
        ("crossshade_outline.hlsl", "OUTLINE_COLOR"),
    ]
    for filename, block_name in mapping:
        fpath = resolved_dir / filename
        if fpath.is_file():
            text = fpath.read_text(encoding="utf-8")
            snippets[block_name] = extract_hlsl_block(text, block_name)
    return snippets


def resolve_master_names(config: Dict[str, Any]) -> Dict[str, str]:
    raw_masters = config.get("masters", {})
    if not isinstance(raw_masters, dict):
        return dict(DEFAULT_MASTER_NAMES)
    resolved = dict(DEFAULT_MASTER_NAMES)
    if "toon" in raw_masters and "surface" not in raw_masters:
        resolved["surface"] = raw_masters["toon"]
    for role in ("surface", "masked", "outline", "visor"):
        if role in raw_masters:
            resolved[role] = raw_masters[role]
    return resolved


def validate_preset(config: Dict[str, Any]) -> List[str]:
    """Validate a material preset dictionary. Returns a list of error strings (empty if valid)."""
    errors: List[str] = []
    if not isinstance(config, dict):
        return ["Preset root must be a JSON object"]

    mat_dir = config.get("material_dir")
    if not isinstance(mat_dir, str) or not mat_dir.startswith("/Game"):
        errors.append("material_dir must be a UE content path starting with '/Game'")
    elif ".." in mat_dir.split("/") or "\x00" in mat_dir:
        errors.append("material_dir must not contain '..' path traversal or null bytes")

    tex_dir = config.get("texture_dir", "")
    if tex_dir and (not isinstance(tex_dir, str) or not tex_dir.startswith("/Game")):
        errors.append("texture_dir must be a UE content path starting with '/Game' when provided")
    elif isinstance(tex_dir, str) and (".." in tex_dir.split("/") or "\x00" in tex_dir):
        errors.append("texture_dir must not contain '..' path traversal or null bytes")

    if "material_backend" in config:
        backend = config.get("material_backend")
        if not isinstance(backend, str) or backend not in VALID_MATERIAL_BACKENDS:
            errors.append(
                f"material_backend must be one of {list(VALID_MATERIAL_BACKENDS)}, got {backend!r}"
            )

    masters = config.get("masters", DEFAULT_MASTER_NAMES)
    if not isinstance(masters, dict):
        errors.append("masters must be an object mapping 'surface', 'masked', 'outline', 'visor' to asset names")
    else:
        resolved_masters = resolve_master_names(config)
        for role in ("surface", "masked", "outline", "visor"):
            mname = resolved_masters.get(role)
            if not isinstance(mname, str) or not mname.strip():
                errors.append(f"masters.{role} must be a non-empty string")

    textures_to_import = config.get("textures_to_import", [])
    if not isinstance(textures_to_import, list):
        errors.append("textures_to_import must be a list")
    else:
        for idx, item in enumerate(textures_to_import):
            if not isinstance(item, dict):
                errors.append(f"textures_to_import[{idx}] must be an object")
                continue
            if not isinstance(item.get("source"), str) or not item["source"].strip():
                errors.append(f"textures_to_import[{idx}].source must be a non-empty file path")
            if not isinstance(item.get("asset_name"), str) or not item["asset_name"].strip():
                errors.append(f"textures_to_import[{idx}].asset_name must be a non-empty asset name")
            if "flip_green_channel" in item and not isinstance(item["flip_green_channel"], bool):
                errors.append(f"textures_to_import[{idx}].flip_green_channel must be a boolean")

    materials = config.get("materials")
    if not isinstance(materials, dict) or not materials:
        errors.append("materials must be a non-empty object mapping Material Instance names to specs")
        return errors

    for mi_name, spec in materials.items():
        if not isinstance(spec, dict):
            errors.append(f"materials.{mi_name} must be an object")
            continue
        master_role = normalize_master_role(spec.get("master"))
        if master_role not in MASTER_PARAMETER_SCHEMA:
            errors.append(
                f"materials.{mi_name}.master must be one of {sorted(MASTER_PARAMETER_SCHEMA.keys())}, got {spec.get('master')!r}"
            )
            continue
        allowed = MASTER_PARAMETER_SCHEMA[master_role]

        textures = spec.get("textures", {})
        if not isinstance(textures, dict):
            errors.append(f"materials.{mi_name}.textures must be an object")
        else:
            for pname, tval in textures.items():
                if pname not in allowed["textures"]:
                    errors.append(f"materials.{mi_name}.textures.{pname} is not a valid parameter on '{master_role}'")
                if not isinstance(tval, str) or not tval.strip():
                    errors.append(f"materials.{mi_name}.textures.{pname} must be a non-empty texture name or path")

        scalars = spec.get("scalars", {})
        if not isinstance(scalars, dict):
            errors.append(f"materials.{mi_name}.scalars must be an object")
        else:
            for pname, sval in scalars.items():
                if pname not in allowed["scalars"]:
                    errors.append(f"materials.{mi_name}.scalars.{pname} is not a valid parameter on '{master_role}'")
                if isinstance(sval, bool) or not isinstance(sval, (int, float)):
                    errors.append(f"materials.{mi_name}.scalars.{pname} must be numeric")

        vectors = spec.get("vectors", {})
        if not isinstance(vectors, dict):
            errors.append(f"materials.{mi_name}.vectors must be an object")
        else:
            for pname, vval in vectors.items():
                if pname not in allowed["vectors"]:
                    errors.append(f"materials.{mi_name}.vectors.{pname} is not a valid parameter on '{master_role}'")
                if not isinstance(vval, list) or len(vval) != 4 or any(
                    isinstance(c, bool) or not isinstance(c, (int, float)) for c in vval
                ):
                    errors.append(f"materials.{mi_name}.vectors.{pname} must be a 4-element numeric [R, G, B, A] list")

    return errors


def resolve_texture_asset_path(tex_ref: str, texture_dir: str) -> str:
    """Resolve either an absolute UE content path (/Game/... or /Engine/...) or a bare texture name."""
    cleaned = tex_ref.strip()
    if cleaned.startswith("/"):
        return cleaned
    return f"{texture_dir.rstrip('/')}/{cleaned}"


# ==============================================================================
# Unreal Engine 5 Material Graph Construction Helpers (Legacy & Substrate)
# ==============================================================================

def _require_unreal() -> None:
    if unreal is None:
        raise RuntimeError(
            "This action must be run inside Unreal Engine 5 Editor Python (module 'unreal' not found)."
        )


def _has_substrate_api() -> bool:
    """Return True when the active Unreal Editor Python API exposes Substrate BSDF nodes."""
    if unreal is None:
        return False
    mat_prop = getattr(unreal, "MaterialProperty", None)
    if mat_prop is None or not hasattr(mat_prop, "MP_FRONT_MATERIAL"):
        return False
    required = (
        "MaterialExpressionSubstrateMetalnessToDiffuseAlbedoF0",
        "MaterialExpressionSubstrateSlabBSDF",
        "MaterialExpressionSubstrateUnlitBSDF",
    )
    return all(getattr(unreal, cls_name, None) is not None for cls_name in required)


def detect_substrate_enabled() -> bool:
    """Detect whether Substrate rendering (r.Substrate != 0) is active in the current UE5 project."""
    if unreal is None:
        return False
    sys_lib = getattr(unreal, "SystemLibrary", None)
    if sys_lib is not None and hasattr(sys_lib, "get_console_variable_int_value"):
        try:
            return int(sys_lib.get_console_variable_int_value("r.Substrate")) != 0
        except Exception:
            pass
    return False


def resolve_material_backend(requested: str = "auto") -> str:
    """Resolve 'auto' | 'legacy' | 'substrate' against the active UE5 runtime configuration."""
    if not isinstance(requested, str) or requested not in VALID_MATERIAL_BACKENDS:
        raise ValueError(
            f"material_backend must be one of {list(VALID_MATERIAL_BACKENDS)}, got {requested!r}"
        )
    substrate_enabled = detect_substrate_enabled()
    has_api = _has_substrate_api()

    if requested == "auto":
        if substrate_enabled:
            if not has_api:
                raise RuntimeError(
                    "Project has r.Substrate=1 enabled, but this Unreal Engine Python API does not expose "
                    "required Substrate expressions (MaterialExpressionSubstrateSlabBSDF / "
                    "MaterialExpressionSubstrateUnlitBSDF / MP_FRONT_MATERIAL). "
                    "Upgrade to UE 5.7+ or disable r.Substrate in Config/DefaultEngine.ini."
                )
            return "substrate"
        return "legacy"

    if requested == "legacy":
        if substrate_enabled:
            raise RuntimeError(
                "Preset requested material_backend='legacy', but this UE5 project has r.Substrate=1 enabled. "
                "Legacy root pins trigger Substrate auto-conversion fallback diagnostics in UE 5.7+. "
                "Switch to material_backend='auto' or 'substrate' in your preset (or pass --material-backend auto), "
                "or set r.Substrate=False under [/Script/Engine.RendererSettings] in Config/DefaultEngine.ini."
            )
        return "legacy"

    # requested == "substrate"
    if not has_api:
        raise RuntimeError(
            "Preset requested material_backend='substrate', but this Unreal Engine version does not expose "
            "native Substrate BSDF expressions (requires UE 5.7+ with Substrate). "
            "Switch to material_backend='auto' or 'legacy' for UE 5.0-5.6 projects."
        )
    if not substrate_enabled:
        raise RuntimeError(
            "Preset requested material_backend='substrate', but r.Substrate is disabled (0) in this UE5 project. "
            "When r.Substrate=0, MP_FRONT_MATERIAL is ignored and compiles an empty default material. "
            "Enable r.Substrate=True under [/Script/Engine.RendererSettings] in Config/DefaultEngine.ini, "
            "or switch material_backend to 'auto' or 'legacy'."
        )
    return "substrate"


def _finalize_master_material(mel: Any, eal: Any, mat: Any, name: str) -> Any:
    mel.recompile_material(mat)
    if hasattr(mel, "get_material_error_expressions"):
        err_exprs = mel.get_material_error_expressions(mat)
        if err_exprs:
            raise RuntimeError(f"{name} compiled with {len(err_exprs)} error expression(s): {err_exprs}")
    if len(mel.get_static_switch_parameter_names(mat)) != 0:
        raise RuntimeError(f"{name} must have 0 static switch parameters")
    if not eal.save_loaded_asset(mat, only_if_is_dirty=False):
        raise RuntimeError(f"Failed to save master material {name}")
    return mat


def _connect(mel: Any, src: Any, src_pin: str, dst: Any, dst_pin: str) -> None:
    ok = mel.connect_material_expressions(src, src_pin, dst, dst_pin)
    if not ok:
        raise RuntimeError(
            f"connect_material_expressions FAILED: "
            f"{src.get_class().get_name()}.{src_pin!r} -> {dst.get_class().get_name()}.{dst_pin!r}"
        )


def _connect_prop(mel: Any, src: Any, src_pin: str, prop: Any) -> None:
    ok = mel.connect_material_property(src, src_pin, prop)
    if not ok:
        raise RuntimeError(
            f"connect_material_property FAILED: {src.get_class().get_name()}.{src_pin!r} -> {prop}"
        )


def _get_or_create_material(at: Any, mel: Any, eal: Any, mat_dir: str, name: str) -> Any:
    """Create a fresh Material or clear an existing Master Material in-place to preserve MI references."""
    path = f"{mat_dir.rstrip('/')}/{name}"
    if eal.does_asset_exist(path):
        mat = eal.load_asset(path)
        if mat is None:
            raise RuntimeError(f"Failed to load existing material {path}")
        mat.modify()
        mel.delete_all_material_expressions(mat)
        return mat
    mat = at.create_asset(name, mat_dir.rstrip("/"), unreal.Material, unreal.MaterialFactoryNew())
    if mat is None:
        raise RuntimeError(f"Failed to create material {path}")
    return mat


def _add_expr(mel: Any, mat: Any, cls: Any, x: int = 0, y: int = 0) -> Any:
    expr = mel.create_material_expression(mat, cls, x, y)
    if expr is None:
        raise RuntimeError(f"Failed to create expression {cls}")
    return expr


def _make_scalar(mel: Any, mat: Any, name: str, val: float, x: int, y: int) -> Any:
    expr = _add_expr(mel, mat, unreal.MaterialExpressionScalarParameter, x, y)
    expr.set_editor_property("parameter_name", name)
    expr.set_editor_property("default_value", float(val))
    return expr


def _make_vector(
    mel: Any, mat: Any, name: str, rgba: Tuple[float, float, float, float], x: int, y: int
) -> Any:
    expr = _add_expr(mel, mat, unreal.MaterialExpressionVectorParameter, x, y)
    expr.set_editor_property("parameter_name", name)
    expr.set_editor_property("default_value", unreal.LinearColor(*rgba))
    return expr


def _make_tex(
    mel: Any, mat: Any, name: str, tex_obj: Any, sampler_type: Any, x: int, y: int
) -> Any:
    if tex_obj is None:
        raise RuntimeError(f"Default texture for parameter {name} is None")
    expr = _add_expr(mel, mat, unreal.MaterialExpressionTextureSampleParameter2D, x, y)
    expr.set_editor_property("parameter_name", name)
    expr.set_editor_property("texture", tex_obj)
    expr.set_editor_property("sampler_type", sampler_type)
    return expr


def _make_mask(
    mel: Any,
    mat: Any,
    src: Any,
    r: bool = False,
    g: bool = False,
    b: bool = False,
    a: bool = False,
    x: int = 0,
    y: int = 0,
) -> Any:
    expr = _add_expr(mel, mat, unreal.MaterialExpressionComponentMask, x, y)
    expr.set_editor_property("r", r)
    expr.set_editor_property("g", g)
    expr.set_editor_property("b", b)
    expr.set_editor_property("a", a)
    _connect(mel, src, "", expr, "")
    return expr


def _make_sky_light_illuminance(mel: Any, mat: Any, x: int, y: int) -> Any:
    """Create SkyAtmosphere light illuminance expression with UE 5.0-5.3 and white fallbacks."""
    on_ground_cls = getattr(unreal, "MaterialExpressionSkyAtmosphereLightIlluminanceOnGround", None)
    if on_ground_cls is not None:
        expr = _add_expr(mel, mat, on_ground_cls, x, y)
        expr.set_editor_property("light_index", 0)
        return expr
    legacy_cls = getattr(unreal, "MaterialExpressionSkyAtmosphereLightIlluminance", None)
    if legacy_cls is not None:
        expr = _add_expr(mel, mat, legacy_cls, x, y)
        expr.set_editor_property("light_index", 0)
        return expr
    expr = _add_expr(mel, mat, unreal.MaterialExpressionConstant3Vector, x, y)
    expr.set_editor_property("constant", unreal.LinearColor(1.0, 1.0, 1.0, 1.0))
    return expr


def _wire_custom_inputs(mel: Any, custom_expr: Any, wires: List[Tuple[str, Any, str]]) -> None:
    custom_inputs = []
    for inp_name, _, _ in wires:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", inp_name)
        custom_inputs.append(ci)
    custom_expr.set_editor_property("inputs", custom_inputs)
    for inp_name, src_node, src_pin in wires:
        _connect(mel, src_node, src_pin, custom_expr, inp_name)


def _import_textures(
    at: Any, eal: Any, texture_dir: str, textures_to_import: List[Dict[str, Any]]
) -> Dict[str, Any]:
    imported: Dict[str, Any] = {}
    for entry in textures_to_import:
        src_path = entry["source"]
        asset_name = entry["asset_name"]
        if not os.path.isfile(src_path):
            raise FileNotFoundError(f"Texture source file not found: {src_path}")
        dest_dir = entry.get("destination_dir", texture_dir).rstrip("/")
        task = unreal.AssetImportTask()
        task.filename = src_path
        task.destination_path = dest_dir
        task.destination_name = asset_name
        task.replace_existing = True
        task.replace_existing_settings = True
        task.automated = True
        task.save = False
        at.import_asset_tasks([task])

        asset_path = f"{dest_dir}/{asset_name}"
        tex = eal.load_asset(asset_path)
        if tex is None:
            raise RuntimeError(f"Failed to load imported texture {asset_path}")

        tex.modify()
        comp_name = entry.get("compression", "TC_DEFAULT")
        comp_enum = getattr(unreal.TextureCompressionSettings, comp_name)
        tex.set_editor_property("compression_settings", comp_enum)
        tex.set_editor_property("srgb", bool(entry.get("srgb", True)))
        lod_name = entry.get("lod_group", "TEXTUREGROUP_CHARACTER")
        tex.set_editor_property("lod_group", getattr(unreal.TextureGroup, lod_name))
        tex.set_editor_property("virtual_texture_streaming", False)

        if "flip_green_channel" in entry:
            tex.set_editor_property("flip_green_channel", bool(entry["flip_green_channel"]))

        if entry.get("clamp", False):
            tex.set_editor_property("address_x", unreal.TextureAddress.TA_CLAMP)
            tex.set_editor_property("address_y", unreal.TextureAddress.TA_CLAMP)

        if not eal.save_loaded_asset(tex, only_if_is_dirty=False):
            raise RuntimeError(f"Failed to save imported texture {asset_path}")
        imported[asset_name] = {
            "path": asset_path,
            "srgb": bool(tex.get_editor_property("srgb")),
            "virtual_texture_streaming": bool(tex.get_editor_property("virtual_texture_streaming")),
            "flip_green_channel": bool(tex.get_editor_property("flip_green_channel")),
        }
    return imported


def _build_master_surface(
    at: Any,
    mel: Any,
    eal: Any,
    mat_dir: str,
    name: str,
    defaults: Dict[str, Any],
    hlsl: Dict[str, str],
    *,
    masked: bool = False,
    backend: str = "legacy",
) -> Any:
    mat = _get_or_create_material(at, mel, eal, mat_dir, name)
    if backend == "legacy":
        mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)
    mat.set_editor_property(
        "blend_mode",
        unreal.BlendMode.BLEND_MASKED if masked else unreal.BlendMode.BLEND_OPAQUE,
    )
    mat.set_editor_property("two_sided", bool(masked))
    mat.set_editor_property("used_with_skeletal_mesh", True)
    if masked:
        mat.set_editor_property("opacity_mask_clip_value", 0.5)

    # Texture parameters (6)
    t_bc = _make_tex(mel, mat, "Bc", defaults["white"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -1600, -700)
    t_mro = _make_tex(mel, mat, "MRO", defaults["linear"], unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR, -1600, -400)
    t_n = _make_tex(mel, mat, "N", defaults["normal"], unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL, -1600, -100)
    t_e = _make_tex(mel, mat, "E", defaults["black"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -1600, 200)
    t_ramp = _make_tex(mel, mat, "RampTex", defaults["white"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -600, 500)
    t_mc = _make_tex(mel, mat, "MatCap", defaults["black"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -600, 800)

    # Scalar parameters
    p_mode = _make_scalar(mel, mat, "ShadingMode", 1.0, -1600, 520)
    p_pbr_mix = _make_scalar(mel, mat, "PBRMix", 0.10, -1600, 600)
    p_metal_boost = _make_scalar(mel, mat, "MetallicPBRBoost", 0.0, -1600, 680)
    p_use_mro = _make_scalar(mel, mat, "UseMRO", 0.0, -1600, 760)
    p_metal_val = _make_scalar(mel, mat, "MetallicValue", 0.0, -1600, 840)
    p_rough_val = _make_scalar(mel, mat, "RoughnessValue", 0.5, -1600, 920)
    p_metal_scale = _make_scalar(mel, mat, "MetallicScale", 1.0, -1600, 1000)
    p_rough_scale = _make_scalar(mel, mat, "RoughnessScale", 1.0, -1600, 1080)
    p_norm_str = _make_scalar(mel, mat, "NormalStrength", 1.0, -1600, 1160)

    p_shadow_border = _make_scalar(mel, mat, "ShadowBorder", 0.279, -1300, 520)
    p_shadow_blur = _make_scalar(mel, mat, "ShadowBlur", 0.359, -1300, 600)
    p_shadow_str = _make_scalar(mel, mat, "ShadowStrength", 1.0, -1300, 680)
    p_shadow2_border = _make_scalar(mel, mat, "Shadow2ndBorder", 0.0, -1300, 760)
    p_shadow2_blur = _make_scalar(mel, mat, "Shadow2ndBlur", 0.1, -1300, 840)
    p_shadow2_str = _make_scalar(mel, mat, "Shadow2ndStrength", 0.0, -1300, 920)
    p_shadow3_border = _make_scalar(mel, mat, "Shadow3rdBorder", 0.0, -1300, 1320)
    p_shadow3_blur = _make_scalar(mel, mat, "Shadow3rdBlur", 0.1, -1300, 1400)
    p_shadow3_str = _make_scalar(mel, mat, "Shadow3rdStrength", 0.0, -1300, 1480)
    p_use_ao = _make_scalar(mel, mat, "UsePreStepAO", 1.0, -1300, 1000)
    p_ao_min = _make_scalar(mel, mat, "AOShiftMin", 0.3, -1300, 1080)
    p_ao_max = _make_scalar(mel, mat, "AOShiftMax", 1.0, -1300, 1160)
    p_ramp_off = _make_scalar(mel, mat, "RampOffset", 0.0, -1300, 1240)

    p_wrap = _make_scalar(mel, mat, "WrappedWrap", 0.5, -1000, 520)
    p_wrap_s = _make_scalar(mel, mat, "WrappedGradStart", 0.0, -1000, 600)
    p_wrap_e = _make_scalar(mel, mat, "WrappedGradEnd", 0.5, -1000, 680)
    p_rim_str = _make_scalar(mel, mat, "RimStrength", 0.0, -1000, 760)
    p_rim_w = _make_scalar(mel, mat, "RimWidth", 0.5, -1000, 840)
    p_rim_sharp = _make_scalar(mel, mat, "RimSharpness", 0.25, -1000, 920)
    p_rim_lmask = _make_scalar(mel, mat, "RimLightMask", 0.0, -1000, 1000)
    p_anti_rim_str = _make_scalar(mel, mat, "AntiRimStrength", 0.0, -1000, 1560)
    p_mc_add = _make_scalar(mel, mat, "MatCapAdd", 0.0, -1000, 1080)
    p_mc_mul = _make_scalar(mel, mat, "MatCapMultiply", 0.0, -1000, 1160)
    p_mc_rep = _make_scalar(mel, mat, "MatCapReplace", 0.0, -1000, 1240)
    p_em_str = _make_scalar(mel, mat, "EmissionStrength", 0.0, -1000, 1320)
    p_tint_str = _make_scalar(mel, mat, "LightColorTintStrength", 0.22, -1000, 1400)
    p_bright = _make_scalar(mel, mat, "OverallBrightness", 1.05, -1000, 1480)

    # Vector parameters (10)
    v_tint = _make_vector(mel, mat, "TintColor", (1.0, 1.0, 1.0, 1.0), -1600, 1350)
    v_shadow_col = _make_vector(mel, mat, "ShadowColor", (0.6231937, 0.6231937, 0.6231937, 1.0), -1600, 1520)
    v_shadow_bcol = _make_vector(mel, mat, "ShadowBorderColor", (0.6724432, 0.6724432, 0.6724432, 1.0), -1600, 1690)
    v_shadow2_col = _make_vector(mel, mat, "Shadow2ndColor", (0.35, 0.35, 0.45, 1.0), -1600, 1860)
    v_shadow3_col = _make_vector(mel, mat, "Shadow3rdColor", (0.25, 0.25, 0.35, 1.0), -1600, 2030)
    v_rim_col = _make_vector(mel, mat, "RimColor", (1.0, 1.0, 1.0, 1.0), -1300, 1560)
    v_anti_rim_col = _make_vector(mel, mat, "AntiRimColor", (1.0, 1.0, 1.0, 1.0), -1300, 2030)
    v_mc_col = _make_vector(mel, mat, "MatCapColor", (1.0, 1.0, 1.0, 1.0), -1300, 1720)
    v_em_col = _make_vector(mel, mat, "EmissionColor", (1.0, 1.0, 1.0, 1.0), -1300, 1880)
    v_fallback_dir = _make_vector(mel, mat, "FallbackLightDir", (-0.30, 0.72, 0.62, 0.0), -1000, 1860)

    # Cycle-free inline FlattenNormal: Normalize(Lerp(N, (0,0,1), 1 - NormalStrength))
    c_flat_z = _add_expr(mel, mat, unreal.MaterialExpressionConstant3Vector, -1350, 20)
    c_flat_z.set_editor_property("constant", unreal.LinearColor(0.0, 0.0, 1.0, 1.0))

    e_flatness = _add_expr(mel, mat, unreal.MaterialExpressionOneMinus, -1350, 120)
    _connect(mel, p_norm_str, "", e_flatness, "")

    e_n_lerp = _add_expr(mel, mat, unreal.MaterialExpressionLinearInterpolate, -1150, -60)
    _connect(mel, t_n, "RGB", e_n_lerp, "A")
    _connect(mel, c_flat_z, "", e_n_lerp, "B")
    _connect(mel, e_flatness, "", e_n_lerp, "Alpha")

    e_flat_n = _add_expr(mel, mat, unreal.MaterialExpressionNormalize, -980, -60)
    _connect(mel, e_n_lerp, "", e_flat_n, "")

    e_t2w = _add_expr(mel, mat, unreal.MaterialExpressionTransform, -820, 40)
    e_t2w.set_editor_property(
        "transform_source_type", unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_TANGENT
    )
    e_t2w.set_editor_property("transform_type", unreal.MaterialVectorCoordTransform.TRANSFORM_WORLD)
    _connect(mel, e_flat_n, "", e_t2w, "")

    e_world_n = _add_expr(mel, mat, unreal.MaterialExpressionNormalize, -650, 40)
    _connect(mel, e_t2w, "", e_world_n, "")

    if masked:
        # Two-sided backface lighting: flip WorldNormal by TwoSidedSign for custom shading/MatCap
        # (MP_NORMAL receives unflipped tangent e_flat_n because UE5 flips it automatically for TwoSided)
        e_two_sided_sign = _add_expr(mel, mat, unreal.MaterialExpressionTwoSidedSign, -650, 140)
        e_shaded_n = _add_expr(mel, mat, unreal.MaterialExpressionMultiply, -480, 40)
        _connect(mel, e_world_n, "", e_shaded_n, "A")
        _connect(mel, e_two_sided_sign, "", e_shaded_n, "B")

        # Per-instance cutoff without static switches: (Bc.A - AlphaCutoff) + 0.5 -> MP_OPACITY_MASK
        p_alpha_cutoff = _make_scalar(mel, mat, "AlphaCutoff", 0.5, -1600, 1240)
        c_mask_bias = _add_expr(mel, mat, unreal.MaterialExpressionConstant, -1250, -820)
        c_mask_bias.set_editor_property("r", 0.5)
        e_mask_sub = _add_expr(mel, mat, unreal.MaterialExpressionSubtract, -1250, -720)
        _connect(mel, t_bc, "A", e_mask_sub, "A")
        _connect(mel, p_alpha_cutoff, "", e_mask_sub, "B")
        e_opacity_mask = _add_expr(mel, mat, unreal.MaterialExpressionAdd, -1050, -740)
        _connect(mel, e_mask_sub, "", e_opacity_mask, "A")
        _connect(mel, c_mask_bias, "", e_opacity_mask, "B")
    else:
        e_shaded_n = e_world_n
        e_opacity_mask = None

    # FallbackLightDir Local -> World
    e_l2w = _add_expr(mel, mat, unreal.MaterialExpressionTransform, -1000, 1860)
    e_l2w.set_editor_property(
        "transform_source_type", unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_LOCAL
    )
    e_l2w.set_editor_property("transform_type", unreal.MaterialVectorCoordTransform.TRANSFORM_WORLD)
    _connect(mel, v_fallback_dir, "", e_l2w, "")

    e_atm_dir = _add_expr(mel, mat, unreal.MaterialExpressionSkyAtmosphereLightDirection, -1000, -700)
    e_atm_dir.set_editor_property("light_index", 0)

    e_atm_col = _make_sky_light_illuminance(mel, mat, -1000, -600)

    e_cam = _add_expr(mel, mat, unreal.MaterialExpressionCameraVectorWS, -1000, 260)

    # Stage 1a: MRO + Effective PBR ratio (R=Metallic, G=Roughness, B=AO, A=EffPBR)
    e_mro_pbr = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -1000, -400)
    e_mro_pbr.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT4)
    e_mro_pbr.set_editor_property("code", hlsl["SURFACE_MRO_PBR"])
    _wire_custom_inputs(
        mel,
        e_mro_pbr,
        [
            ("MRO", t_mro, "RGB"),
            ("UseMRO", p_use_mro, ""),
            ("MetallicValue", p_metal_val, ""),
            ("RoughnessValue", p_rough_val, ""),
            ("MetallicScale", p_metal_scale, ""),
            ("RoughnessScale", p_rough_scale, ""),
            ("PBRMix", p_pbr_mix, ""),
            ("MetallicPBRBoost", p_metal_boost, ""),
            ("ShadingMode", p_mode, ""),
        ],
    )
    e_eff_metal = _make_mask(mel, mat, e_mro_pbr, r=True, x=-720, y=-480)
    e_eff_rough = _make_mask(mel, mat, e_mro_pbr, g=True, x=-720, y=-400)
    e_eff_ao = _make_mask(mel, mat, e_mro_pbr, b=True, x=-720, y=-320)
    e_eff_pbr = _make_mask(mel, mat, e_mro_pbr, a=True, x=-720, y=-240)

    # Stage 1b: LightMap + RampU (R=RampU, G=AORemap, B=LightMap, A=NdotL)
    e_lightmap = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -1000, 120)
    e_lightmap.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT4)
    e_lightmap.set_editor_property("code", hlsl["SURFACE_LIGHTMAP"])
    _wire_custom_inputs(
        mel,
        e_lightmap,
        [
            ("WorldNormal", e_shaded_n, ""),
            ("AtmDir", e_atm_dir, ""),
            ("FallbackWorldDir", e_l2w, ""),
            ("AO", e_eff_ao, ""),
            ("UsePreStepAO", p_use_ao, ""),
            ("AOShiftMin", p_ao_min, ""),
            ("AOShiftMax", p_ao_max, ""),
            ("RampOffset", p_ramp_off, ""),
        ],
    )
    e_ramp_u = _make_mask(mel, mat, e_lightmap, r=True, x=-820, y=460)
    c_half = _add_expr(mel, mat, unreal.MaterialExpressionConstant, -820, 540)
    c_half.set_editor_property("r", 0.5)
    e_ramp_uv = _add_expr(mel, mat, unreal.MaterialExpressionAppendVector, -720, 500)
    _connect(mel, e_ramp_u, "", e_ramp_uv, "A")
    _connect(mel, c_half, "", e_ramp_uv, "B")
    _connect(mel, e_ramp_uv, "", t_ramp, "UVs")

    # Stage 1c: Upright Z-up MatCap UV (normal-mapped WorldNormal)
    e_mc_uv = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -820, 800)
    e_mc_uv.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT2)
    e_mc_uv.set_editor_property("code", hlsl["MATCAP_UV"])
    _wire_custom_inputs(mel, e_mc_uv, [("V", e_cam, ""), ("N", e_shaded_n, "")])
    _connect(mel, e_mc_uv, "", t_mc, "UVs")

    # Stage 1d: Tinted + MatCap-blended Albedo shared by Deferred PBR BaseColor & Stylized Diffuse
    e_albedo = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -350, -550)
    e_albedo.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    e_albedo.set_editor_property("code", hlsl["SURFACE_ALBEDO"])
    _wire_custom_inputs(
        mel,
        e_albedo,
        [
            ("Bc", t_bc, "RGB"),
            ("TintColor", v_tint, ""),
            ("MatCapRGB", t_mc, "RGB"),
            ("MatCapColor", v_mc_col, ""),
            ("MatCapMultiply", p_mc_mul, ""),
            ("MatCapReplace", p_mc_rep, ""),
        ],
    )

    e_bc_pbr = _add_expr(mel, mat, unreal.MaterialExpressionMultiply, -80, -550)
    _connect(mel, e_albedo, "", e_bc_pbr, "A")
    _connect(mel, e_eff_pbr, "", e_bc_pbr, "B")

    # Stage 2: Unified Multi-Style Stylized Shading + Rim + MatCap Add + Emission
    e_shade = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -80, 260)
    e_shade.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    e_shade.set_editor_property("code", hlsl["SURFACE_SHADE"])
    _wire_custom_inputs(
        mel,
        e_shade,
        [
            ("Albedo", e_albedo, ""),
            ("WorldNormal", e_shaded_n, ""),
            ("CameraVec", e_cam, ""),
            ("LightData", e_lightmap, ""),
            ("AtmCol", e_atm_col, ""),
            ("LightColorTintStrength", p_tint_str, ""),
            ("OverallBrightness", p_bright, ""),
            ("ShadingMode", p_mode, ""),
            ("EffPBR", e_eff_pbr, ""),
            ("RampRGB", t_ramp, "RGB"),
            ("ShadowBorder", p_shadow_border, ""),
            ("ShadowBlur", p_shadow_blur, ""),
            ("ShadowStrength", p_shadow_str, ""),
            ("ShadowColor", v_shadow_col, ""),
            ("ShadowBorderColor", v_shadow_bcol, ""),
            ("Shadow2ndBorder", p_shadow2_border, ""),
            ("Shadow2ndBlur", p_shadow2_blur, ""),
            ("Shadow2ndStrength", p_shadow2_str, ""),
            ("Shadow2ndColor", v_shadow2_col, ""),
            ("Shadow3rdBorder", p_shadow3_border, ""),
            ("Shadow3rdBlur", p_shadow3_blur, ""),
            ("Shadow3rdStrength", p_shadow3_str, ""),
            ("Shadow3rdColor", v_shadow3_col, ""),
            ("WrappedWrap", p_wrap, ""),
            ("WrappedGradStart", p_wrap_s, ""),
            ("WrappedGradEnd", p_wrap_e, ""),
            ("RimColor", v_rim_col, ""),
            ("RimStrength", p_rim_str, ""),
            ("RimWidth", p_rim_w, ""),
            ("RimSharpness", p_rim_sharp, ""),
            ("RimLightMask", p_rim_lmask, ""),
            ("AntiRimColor", v_anti_rim_col, ""),
            ("AntiRimStrength", p_anti_rim_str, ""),
            ("MatCapRGB", t_mc, "RGB"),
            ("MatCapA", t_mc, "A"),
            ("MatCapColor", v_mc_col, ""),
            ("MatCapAdd", p_mc_add, ""),
            ("EmissiveTex", t_e, "RGB"),
            ("EmissionColor", v_em_col, ""),
            ("EmissionStrength", p_em_str, ""),
        ],
    )

    # Critical UE 5.4 pin rule: MaterialExpressionEyeAdaptationInverse ONLY accepts "" for LightValue
    e_ea = _add_expr(mel, mat, unreal.MaterialExpressionEyeAdaptationInverse, 220, 260)
    _connect(mel, e_shade, "", e_ea, "")

    e_clamp = _add_expr(mel, mat, unreal.MaterialExpressionClamp, 420, 260)
    e_clamp.set_editor_property("min_default", 0.0)
    e_clamp.set_editor_property("max_default", 500.0)
    _connect(mel, e_ea, "", e_clamp, "")

    if backend == "substrate":
        # Native UE 5.7+ Substrate graph: MetalnessToDiffuseAlbedoF0 -> SubstrateSlabBSDF -> MP_FRONT_MATERIAL
        # SlabBSDF.Normal respects the main material node space (bTangentSpaceNormal=True by default).
        e_m2df0 = _add_expr(
            mel, mat, unreal.MaterialExpressionSubstrateMetalnessToDiffuseAlbedoF0, 320, -480
        )
        _connect(mel, e_bc_pbr, "", e_m2df0, "BaseColor")
        _connect(mel, e_eff_metal, "", e_m2df0, "Metallic")

        e_slab = _add_expr(mel, mat, unreal.MaterialExpressionSubstrateSlabBSDF, 620, -160)
        _connect(mel, e_m2df0, "DiffuseAlbedo", e_slab, "Diffuse Albedo")
        _connect(mel, e_m2df0, "F0", e_slab, "F0")
        _connect(mel, e_eff_rough, "", e_slab, "Roughness")
        _connect(mel, e_flat_n, "", e_slab, "Normal")
        _connect(mel, e_clamp, "", e_slab, "Emissive Color")

        _connect_prop(mel, e_slab, "", unreal.MaterialProperty.MP_FRONT_MATERIAL)
        _connect_prop(mel, e_eff_ao, "", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
        if e_opacity_mask is not None:
            _connect_prop(mel, e_opacity_mask, "", unreal.MaterialProperty.MP_OPACITY_MASK)
    else:
        _connect_prop(mel, e_bc_pbr, "", unreal.MaterialProperty.MP_BASE_COLOR)
        _connect_prop(mel, e_eff_metal, "", unreal.MaterialProperty.MP_METALLIC)
        _connect_prop(mel, e_eff_rough, "", unreal.MaterialProperty.MP_ROUGHNESS)
        _connect_prop(mel, e_eff_ao, "", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
        _connect_prop(mel, e_flat_n, "", unreal.MaterialProperty.MP_NORMAL)
        _connect_prop(mel, e_clamp, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
        if e_opacity_mask is not None:
            _connect_prop(mel, e_opacity_mask, "", unreal.MaterialProperty.MP_OPACITY_MASK)

    return _finalize_master_material(mel, eal, mat, name)


def _build_master_masked(
    at: Any,
    mel: Any,
    eal: Any,
    mat_dir: str,
    name: str,
    defaults: Dict[str, Any],
    hlsl: Dict[str, str],
    *,
    backend: str = "legacy",
) -> Any:
    return _build_master_surface(
        at, mel, eal, mat_dir, name, defaults, hlsl, masked=True, backend=backend
    )


def _build_master_outline(
    at: Any,
    mel: Any,
    eal: Any,
    mat_dir: str,
    name: str,
    defaults: Dict[str, Any],
    hlsl: Dict[str, str],
    *,
    backend: str = "legacy",
) -> Any:
    mat = _get_or_create_material(at, mel, eal, mat_dir, name)
    if backend == "legacy":
        mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    mat.set_editor_property("two_sided", False)
    mat.set_editor_property("used_with_skeletal_mesh", True)

    t_bc = _make_tex(mel, mat, "Bc", defaults["white"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -900, -250)
    v_col = _make_vector(mel, mat, "OutlineColor", (0.0, 0.0, 0.0, 1.0), -900, 0)
    p_tint_mix = _make_scalar(mel, mat, "OutlineTintMix", 0.0, -900, 180)
    p_tint_dark = _make_scalar(mel, mat, "OutlineTintDarken", 0.35, -900, 260)
    p_em = _make_scalar(mel, mat, "OutlineEmission", 0.0, -900, 340)

    e_col = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -500, 0)
    e_col.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    e_col.set_editor_property("code", hlsl["OUTLINE_COLOR"])
    _wire_custom_inputs(
        mel,
        e_col,
        [
            ("Bc", t_bc, "RGB"),
            ("OutlineColor", v_col, ""),
            ("OutlineTintMix", p_tint_mix, ""),
            ("OutlineTintDarken", p_tint_dark, ""),
            ("OutlineEmission", p_em, ""),
        ],
    )

    e_ea = _add_expr(mel, mat, unreal.MaterialExpressionEyeAdaptationInverse, -200, 0)
    _connect(mel, e_col, "", e_ea, "")

    e_clamp = _add_expr(mel, mat, unreal.MaterialExpressionClamp, 50, 0)
    e_clamp.set_editor_property("min_default", 0.0)
    e_clamp.set_editor_property("max_default", 500.0)
    _connect(mel, e_ea, "", e_clamp, "")

    if backend == "substrate":
        e_unlit = _add_expr(mel, mat, unreal.MaterialExpressionSubstrateUnlitBSDF, 280, 0)
        _connect(mel, e_clamp, "", e_unlit, "EmissiveColor")
        _connect_prop(mel, e_unlit, "", unreal.MaterialProperty.MP_FRONT_MATERIAL)
    else:
        _connect_prop(mel, e_clamp, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    return _finalize_master_material(mel, eal, mat, name)


def _build_master_visor(
    at: Any,
    mel: Any,
    eal: Any,
    mat_dir: str,
    name: str,
    defaults: Dict[str, Any],
    hlsl: Dict[str, str],
    *,
    backend: str = "legacy",
) -> Any:
    mat = _get_or_create_material(at, mel, eal, mat_dir, name)
    if backend == "legacy":
        mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    mat.set_editor_property("two_sided", False)
    mat.set_editor_property("used_with_skeletal_mesh", True)

    t_bc = _make_tex(mel, mat, "Bc", defaults["white"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -900, -250)
    t_mc = _make_tex(mel, mat, "MatCap", defaults["white"], unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, -500, 100)

    p_op = _make_scalar(mel, mat, "OpacityVal", 0.7451, -500, 650)
    p_mc_add = _make_scalar(mel, mat, "MatCapAddToLight", 0.65, -900, 350)
    p_fres = _make_scalar(mel, mat, "FresnelRimStrength", 0.28, -900, 430)
    p_bright = _make_scalar(mel, mat, "OverallBrightness", 1.0, -900, 510)

    v_tint = _make_vector(mel, mat, "TintColor", (1.0, 1.0, 1.0, 1.0), -900, 620)
    v_fres_col = _make_vector(mel, mat, "FresnelColor", (0.75, 0.94, 1.0, 1.0), -900, 800)

    e_cam = _add_expr(mel, mat, unreal.MaterialExpressionCameraVectorWS, -1050, 50)
    e_vn = _add_expr(mel, mat, unreal.MaterialExpressionVertexNormalWS, -1050, 170)

    e_uv = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -750, 100)
    e_uv.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT2)
    e_uv.set_editor_property("code", hlsl["MATCAP_UV"])
    _wire_custom_inputs(mel, e_uv, [("V", e_cam, ""), ("N", e_vn, "")])
    _connect(mel, e_uv, "", t_mc, "UVs")

    e_comb = _add_expr(mel, mat, unreal.MaterialExpressionCustom, -150, 150)
    e_comb.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    e_comb.set_editor_property("code", hlsl["VISOR_COMBINE"])
    _wire_custom_inputs(
        mel,
        e_comb,
        [
            ("Bc", t_bc, "RGB"),
            ("TintColor", v_tint, ""),
            ("MatCapRGB", t_mc, "RGB"),
            ("MatCapA", t_mc, "A"),
            ("MatCapAddToLight", p_mc_add, ""),
            ("OverallBrightness", p_bright, ""),
            ("FresnelColor", v_fres_col, ""),
            ("FresnelRimStrength", p_fres, ""),
            ("N", e_vn, ""),
            ("V", e_cam, ""),
        ],
    )

    e_ea = _add_expr(mel, mat, unreal.MaterialExpressionEyeAdaptationInverse, 150, 150)
    _connect(mel, e_comb, "", e_ea, "")

    e_clamp = _add_expr(mel, mat, unreal.MaterialExpressionClamp, 350, 150)
    e_clamp.set_editor_property("min_default", 0.0)
    e_clamp.set_editor_property("max_default", 500.0)
    _connect(mel, e_ea, "", e_clamp, "")

    if backend == "substrate":
        # Direct premultiplied EmissiveColor + TransmittanceColor into SubstrateUnlitBSDF
        # (avoids SubstrateWeight + BLEND_TRANSLUCENT DXC array-index bug in UE 5.9).
        e_op_clamp = _add_expr(mel, mat, unreal.MaterialExpressionClamp, 350, 420)
        e_op_clamp.set_editor_property("min_default", 0.0)
        e_op_clamp.set_editor_property("max_default", 1.0)
        _connect(mel, p_op, "", e_op_clamp, "")

        e_em_premul = _add_expr(mel, mat, unreal.MaterialExpressionMultiply, 560, 180)
        _connect(mel, e_clamp, "", e_em_premul, "A")
        _connect(mel, e_op_clamp, "", e_em_premul, "B")

        e_trans = _add_expr(mel, mat, unreal.MaterialExpressionOneMinus, 560, 420)
        _connect(mel, e_op_clamp, "", e_trans, "")

        e_unlit = _add_expr(mel, mat, unreal.MaterialExpressionSubstrateUnlitBSDF, 780, 240)
        _connect(mel, e_em_premul, "", e_unlit, "EmissiveColor")
        _connect(mel, e_trans, "", e_unlit, "TransmittanceColor")
        _connect_prop(mel, e_unlit, "", unreal.MaterialProperty.MP_FRONT_MATERIAL)
    else:
        _connect_prop(mel, e_clamp, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
        _connect_prop(mel, p_op, "", unreal.MaterialProperty.MP_OPACITY)

    return _finalize_master_material(mel, eal, mat, name)


def build_from_config(config: Dict[str, Any], hlsl_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Build Master Materials and Material Instances inside UE5 Editor from a validated preset."""
    _require_unreal()
    errors = validate_preset(config)
    if errors:
        raise ValueError("Invalid preset configuration:\n  - " + "\n  - ".join(errors))

    at = unreal.AssetToolsHelpers.get_asset_tools()
    mel = unreal.MaterialEditingLibrary
    eal = unreal.EditorAssetLibrary

    mat_dir = config["material_dir"].rstrip("/")
    tex_dir = config.get("texture_dir", "").rstrip("/")
    require_no_vt = bool(config.get("require_no_virtual_textures", True))
    requested_backend = str(config.get("material_backend", "auto"))
    backend = resolve_material_backend(requested_backend)
    master_names = resolve_master_names(config)
    hlsl = load_hlsl_snippets(hlsl_dir)

    report: Dict[str, Any] = {
        "material_backend": backend,
        "requested_material_backend": requested_backend,
        "imported_textures": {},
        "masters": {},
        "instances": {},
        "warnings": [],
    }

    # 1. Optional texture imports
    if config.get("textures_to_import"):
        report["imported_textures"] = _import_textures(at, eal, tex_dir, config["textures_to_import"])

    # 2. Load verified built-in /Engine/ default textures
    defaults = {}
    for key, asset_path in ENGINE_DEFAULT_TEXTURES.items():
        obj = eal.load_asset(asset_path)
        if obj is None:
            raise RuntimeError(f"Missing required built-in /Engine/ texture: {asset_path}")
        defaults[key] = obj

    # 3. Build / update 4 zero-static-switch Master Materials in-place
    master_objs = {
        "surface": _build_master_surface(
            at, mel, eal, mat_dir, master_names["surface"], defaults, hlsl, backend=backend
        ),
        "masked": _build_master_masked(
            at, mel, eal, mat_dir, master_names["masked"], defaults, hlsl, backend=backend
        ),
        "outline": _build_master_outline(
            at, mel, eal, mat_dir, master_names["outline"], defaults, hlsl, backend=backend
        ),
        "visor": _build_master_visor(
            at, mel, eal, mat_dir, master_names["visor"], defaults, hlsl, backend=backend
        ),
    }

    for role, mat_obj in master_objs.items():
        report["masters"][master_names[role]] = {
            "role": role,
            "path": mat_obj.get_path_name(),
            "scalars": [str(n) for n in mel.get_scalar_parameter_names(mat_obj)],
            "vectors": [str(n) for n in mel.get_vector_parameter_names(mat_obj)],
            "textures": [str(n) for n in mel.get_texture_parameter_names(mat_obj)],
            "static_switches": [str(n) for n in mel.get_static_switch_parameter_names(mat_obj)],
        }

    # 4. Build / update all Material Instances
    for mi_name, spec in config["materials"].items():
        mi_path = f"{mat_dir}/{mi_name}"
        if eal.does_asset_exist(mi_path):
            mi = eal.load_asset(mi_path)
            if mi is None:
                raise RuntimeError(f"Failed to load existing MaterialInstance {mi_path}")
        else:
            mi = at.create_asset(
                mi_name,
                mat_dir,
                unreal.MaterialInstanceConstant,
                unreal.MaterialInstanceConstantFactoryNew(),
            )
            if mi is None:
                raise RuntimeError(f"Failed to create MaterialInstance {mi_path}")

        role = normalize_master_role(spec["master"])
        parent_mat = master_objs[role]
        parent_tex_names = set(str(n) for n in mel.get_texture_parameter_names(parent_mat))
        parent_scalar_names = set(str(n) for n in mel.get_scalar_parameter_names(parent_mat))
        parent_vector_names = set(str(n) for n in mel.get_vector_parameter_names(parent_mat))

        mi.modify()
        mel.clear_all_material_instance_parameters(mi)
        mel.set_material_instance_parent(mi, parent_mat)
        mel.update_material_instance(mi)

        textures_spec = spec.get("textures", {})
        scalars_spec = spec.get("scalars", {})
        vectors_spec = spec.get("vectors", {})

        if role in ("surface", "masked") and "MRO" in textures_spec and float(scalars_spec.get("UseMRO", 0.0)) <= 0.0:
            warn_msg = (
                f"{mi_name}: binds 'MRO' texture but UseMRO is not > 0.0; "
                f"set scalars.UseMRO = 1.0 to sample the packed MRO map."
            )
            report["warnings"].append(warn_msg)
            unreal.log_warning(f"[CrossShade] {warn_msg}")

        bound_textures: Dict[str, str] = {}
        for pname, tex_ref in textures_spec.items():
            tpath = resolve_texture_asset_path(tex_ref, tex_dir)
            tobj = eal.load_asset(tpath)
            if tobj is None:
                raise RuntimeError(f"Missing texture asset {tpath} required by {mi_name}.{pname}")
            if require_no_vt and bool(tobj.get_editor_property("virtual_texture_streaming")):
                raise RuntimeError(
                    f"Texture {tpath} has VirtualTextureStreaming=True (set require_no_virtual_textures=false to allow)"
                )
            ok = mel.set_material_instance_texture_parameter_value(mi, pname, tobj)
            if not ok:
                cur_tex = mel.get_material_instance_texture_parameter_value(mi, pname)
                if pname not in parent_tex_names or cur_tex != tobj:
                    raise RuntimeError(f"Failed to bind texture {pname}={tpath} on {mi_name}")
            bound_textures[pname] = tpath

        for pname, sval in scalars_spec.items():
            fval = float(sval)
            ok = mel.set_material_instance_scalar_parameter_value(mi, pname, fval)
            if not ok:
                cur_val = float(mel.get_material_instance_scalar_parameter_value(mi, pname))
                if pname not in parent_scalar_names or abs(cur_val - fval) > 1e-4:
                    raise RuntimeError(f"Failed to set scalar {pname}={sval} on {mi_name}")

        for pname, rgba in vectors_spec.items():
            color = unreal.LinearColor(float(rgba[0]), float(rgba[1]), float(rgba[2]), float(rgba[3]))
            ok = mel.set_material_instance_vector_parameter_value(mi, pname, color)
            if not ok:
                cur_col = mel.get_material_instance_vector_parameter_value(mi, pname)
                same = (
                    pname in parent_vector_names
                    and abs(float(cur_col.r) - color.r) <= 1e-4
                    and abs(float(cur_col.g) - color.g) <= 1e-4
                    and abs(float(cur_col.b) - color.b) <= 1e-4
                    and abs(float(cur_col.a) - color.a) <= 1e-4
                )
                if not same:
                    raise RuntimeError(f"Failed to set vector {pname}={rgba} on {mi_name}")

        mel.update_material_instance(mi)
        ss_names = mel.get_static_switch_parameter_names(mi)
        if len(ss_names) != 0:
            raise RuntimeError(f"{mi_name} unexpectedly has static switch parameters: {ss_names}")
        if not eal.save_loaded_asset(mi, only_if_is_dirty=False):
            raise RuntimeError(f"Failed to save MaterialInstance {mi_path}")

        report["instances"][mi_name] = {
            "parent": parent_mat.get_path_name(),
            "textures": bound_textures,
            "scalars": scalars_spec,
            "vectors": vectors_spec,
            "static_switch_count": len(ss_names),
        }

    unreal.log(
        f"[CrossShade] Built {len(master_objs)} masters ({backend}) and {len(report['instances'])} Material Instances in {mat_dir}"
    )
    return report


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build native UE5 CrossShade Master Materials and Material Instances from a JSON preset."
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("CROSSSHADE_CONFIG") or os.environ.get("POIYOMI_CONFIG"),
        help="Path to material preset JSON (or set CROSSSHADE_CONFIG env var).",
    )
    parser.add_argument(
        "--material-dir",
        default=None,
        help="Optional override for config.material_dir (e.g. /Game/Characters/Hero/Materials).",
    )
    parser.add_argument(
        "--texture-dir",
        default=None,
        help="Optional override for config.texture_dir (e.g. /Game/Characters/Hero/Textures).",
    )
    parser.add_argument(
        "--material-backend",
        choices=list(VALID_MATERIAL_BACKENDS),
        default=None,
        help="Optional override for config.material_backend ('auto', 'legacy', or 'substrate').",
    )
    parser.add_argument(
        "--hlsl-dir",
        default=None,
        help="Optional directory containing crossshade_*.hlsl files (defaults to ./hlsl next to this script).",
    )
    parser.add_argument(
        "--report",
        default=None,
        help="Optional output path to write a JSON build summary report.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate preset JSON and HLSL snippets without running Unreal Editor operations.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if not args.config:
        print("Error: --config (or CROSSSHADE_CONFIG environment variable) is required.", file=sys.stderr)
        return 2

    cfg_path = Path(args.config)
    config = json.loads(cfg_path.read_text(encoding="utf-8"))
    if args.material_dir:
        config["material_dir"] = args.material_dir
    if args.texture_dir:
        config["texture_dir"] = args.texture_dir
    if args.material_backend:
        config["material_backend"] = args.material_backend

    errors = validate_preset(config)
    if errors:
        print("Preset validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    hlsl_dir = Path(args.hlsl_dir) if args.hlsl_dir else None
    snippets = load_hlsl_snippets(hlsl_dir)
    if args.dry_run:
        backend_label = config.get("material_backend", "auto")
        print(
            f"Dry run OK: {len(config['materials'])} Material Instances validated, "
            f"{len(snippets)} HLSL blocks loaded (material_backend={backend_label})."
        )
        return 0

    report = build_from_config(config, hlsl_dir=hlsl_dir)
    if args.report:
        out_path = Path(args.report)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
