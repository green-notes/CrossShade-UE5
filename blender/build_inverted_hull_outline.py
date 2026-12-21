#!/usr/bin/env python3
"""Parameterized Blender 4.x / 5.x inverted-hull outline generator for UE 5.4 meshes.

Generates a watertight backface-culled inverted-hull outline shell on a rigged skeletal mesh
(or static mesh) while preserving all original material slots, UVs, color attributes, custom
split normals, vertex weights, and Shape Keys / Morph Targets (ARKit / VRChat visemes)
byte-for-byte — transferring morph deltas cleanly onto the extruded outline shell.

Key features:
  - Angle-weighted Newell smooth normals welded across coincident 3D vertices (welds UV seams
    and hard edges so sharp spikes, hair tufts, and cloth hems never crack apart).
  - Flipped triangle winding so standard UE5 TwoSided=False backface culling renders only the
    outer silhouette rim.
  - Configurable per-slot outline widths, bone-weight prefix masking (e.g., eyelids/lips/mouth),
    open-boundary BFS hop attenuation, and optional small disconnected interior island exclusion.
  - Writes `-N_smooth` into outline custom split normals (so `-VertexNormalWS` in UE5 yields
    the exact bone-skinned outward push direction) and stores normalized outline weight in
    `VertexColor.R` (with rest-pose smooth normal encoded in `GBA`).

Usage (Blender 4.x / 5.x headless CLI):
    blender --background --python blender/build_inverted_hull_outline.py -- \
        --input character.blend \
        --output character_outlined.fbx \
        --config outline_config.json \
        --outline-material-name MI_Char_Outline \
        --fbx-scale 0.01

Pure-Python math, topology, and config validation helpers can be imported and unit-tested
without Blender installed.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore
except ImportError:
    bpy = None
    Vector = None

Vec3 = Tuple[float, float, float]

DEFAULT_OUTLINE_CONFIG: Dict[str, Any] = {
    "outline_material_name": "MI_Char_Outline",
    "width_unit": "cm",
    "weld_tolerance": 0.01,
    "seam_tuck": 0.0,
    "default_width": 0.0,
    "exclude_slots": [],
    "slots": {},
    "mask_bone_prefixes": ["Eyelid", "EyeLid", "Lip", "Mouth", "Teeth", "Tongue"],
    "bone_mask_min_weight": 0.02,
    "bone_mask_full_weight": 0.14,
    "boundary_mask_slots": [],
    "boundary_hop_ramp": [0.0, 0.0, 0.20, 0.60],
    "exclude_small_islands": {
        "enabled": False,
        "slots": [],
        "max_verts": 45,
        "bone_prefixes": ["Teeth", "Tongue", "Mouth"],
    },
    "write_split_normals": True,
    "write_vertex_color": True,
    "color_attribute_name": "Attribute",
    "preserve_shape_keys": True,
}


# ==============================================================================
# Pure-Python Math, Topology & Validation Helpers (Testable Without Blender)
# ==============================================================================

def pos_key(coord: Sequence[float], weld_tolerance: float = 0.01) -> Tuple[int, int, int]:
    """Quantize a 3D coordinate to an integer spatial weld bucket."""
    if weld_tolerance <= 0.0:
        raise ValueError("weld_tolerance must be > 0")
    inv = 1.0 / float(weld_tolerance)
    return (
        int(round(float(coord[0]) * inv)),
        int(round(float(coord[1]) * inv)),
        int(round(float(coord[2]) * inv)),
    )


def vec_sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (float(a[0]) - float(b[0]), float(a[1]) - float(b[1]), float(a[2]) - float(b[2]))


def vec_length(v: Sequence[float]) -> float:
    return math.sqrt(float(v[0]) ** 2 + float(v[1]) ** 2 + float(v[2]) ** 2)


def vec_normalize(v: Sequence[float]) -> Vec3:
    length = vec_length(v)
    if length < 1e-12:
        return (0.0, 0.0, 0.0)
    return (float(v[0]) / length, float(v[1]) / length, float(v[2]) / length)


def vec_dot(a: Sequence[float], b: Sequence[float]) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def vec_angle(a: Sequence[float], b: Sequence[float]) -> float:
    """Return the angle in radians between two 3D vectors (0.0 if either is degenerate)."""
    la = vec_length(a)
    lb = vec_length(b)
    if la < 1e-12 or lb < 1e-12:
        return 0.0
    cos_theta = max(-1.0, min(1.0, vec_dot(a, b) / (la * lb)))
    return math.acos(cos_theta)


def compute_polygon_normal_newell(points: Sequence[Sequence[float]]) -> Vec3:
    """Compute a unit polygon normal using Newell's method (robust for tris, quads, and ngons)."""
    m = len(points)
    if m < 3:
        return (0.0, 0.0, 0.0)
    nx = 0.0
    ny = 0.0
    nz = 0.0
    for k in range(m):
        c1 = points[k]
        c2 = points[(k + 1) % m]
        nx += (float(c1[1]) - float(c2[1])) * (float(c1[2]) + float(c2[2]))
        ny += (float(c1[2]) - float(c2[2])) * (float(c1[0]) + float(c2[0]))
        nz += (float(c1[0]) - float(c2[0])) * (float(c1[1]) + float(c2[1]))
    return vec_normalize((nx, ny, nz))


def compute_angle_weighted_welded_normals(
    coords: Sequence[Sequence[float]],
    polygons: Sequence[Sequence[int]],
    weld_tolerance: float = 0.01,
    fallback_normals: Optional[Sequence[Sequence[float]]] = None,
) -> Dict[int, Vec3]:
    """Compute angle-weighted smooth outward normals welded across coincident 3D positions.

    Coincident vertices separated by UV seams or hard edges fall into the same spatial bucket
    and receive an identical normalized smooth outward normal, guaranteeing a watertight shell.
    """
    bucket_accum: Dict[Tuple[int, int, int], List[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    vert_bucket: Dict[int, Tuple[int, int, int]] = {}

    for vs in polygons:
        m = len(vs)
        if m < 3:
            continue
        pts = [coords[vi] for vi in vs]
        fn = compute_polygon_normal_newell(pts)
        if vec_length(fn) < 1e-10:
            continue
        for k in range(m):
            vi = vs[k]
            v_prev = vec_sub(pts[(k - 1) % m], pts[k])
            v_next = vec_sub(pts[(k + 1) % m], pts[k])
            ang = vec_angle(v_prev, v_next)
            bk = pos_key(pts[k], weld_tolerance)
            vert_bucket[vi] = bk
            acc = bucket_accum[bk]
            acc[0] += fn[0] * ang
            acc[1] += fn[1] * ang
            acc[2] += fn[2] * ang

    result: Dict[int, Vec3] = {}
    for vi, bk in vert_bucket.items():
        acc = bucket_accum[bk]
        n = vec_normalize(acc)
        if vec_length(n) > 1e-10:
            result[vi] = n
        elif fallback_normals is not None and vi < len(fallback_normals):
            result[vi] = vec_normalize(fallback_normals[vi])
        else:
            result[vi] = (0.0, 0.0, 1.0)
    return result


def build_vertex_adjacency(polygons: Sequence[Sequence[int]]) -> Dict[int, Set[int]]:
    """Build undirected vertex adjacency graph from polygon vertex index lists."""
    adj: Dict[int, Set[int]] = defaultdict(set)
    for vs in polygons:
        m = len(vs)
        for k in range(m):
            a = vs[k]
            b = vs[(k + 1) % m]
            adj[a].add(b)
            adj[b].add(a)
    return adj


def find_open_boundary_vertices(polygons: Sequence[Sequence[int]]) -> Set[int]:
    """Return vertices belonging to open boundary edges (edges shared by exactly 1 polygon)."""
    edge_counts: Dict[Tuple[int, int], int] = defaultdict(int)
    for vs in polygons:
        m = len(vs)
        for k in range(m):
            a = vs[k]
            b = vs[(k + 1) % m]
            key = (a, b) if a < b else (b, a)
            edge_counts[key] += 1
    boundary: Set[int] = set()
    for (a, b), count in edge_counts.items():
        if count == 1:
            boundary.add(a)
            boundary.add(b)
    return boundary


def find_connected_components(
    vertices: Iterable[int], adjacency: Dict[int, Set[int]]
) -> List[List[int]]:
    """Return connected vertex islands sorted largest-first."""
    allowed = set(vertices)
    visited: Set[int] = set()
    components: List[List[int]] = []
    for v in allowed:
        if v in visited:
            continue
        comp: List[int] = []
        q = deque([v])
        visited.add(v)
        while q:
            u = q.popleft()
            comp.append(u)
            for nb in adjacency.get(u, ()):
                if nb in allowed and nb not in visited:
                    visited.add(nb)
                    q.append(nb)
        components.append(comp)
    components.sort(key=len, reverse=True)
    return components


def bfs_hops(
    seed_set: Iterable[int],
    adjacency: Dict[int, Set[int]],
    allowed_set: Optional[Set[int]] = None,
    max_hops: int = 4,
) -> Dict[int, int]:
    """Compute shortest edge-hop distances up to max_hops from a seed vertex set."""
    dist: Dict[int, int] = {}
    q: deque[int] = deque()
    for v in seed_set:
        if allowed_set is None or v in allowed_set:
            dist[v] = 0
            q.append(v)
    while q:
        u = q.popleft()
        d = dist[u]
        if d >= max_hops:
            continue
        for nb in adjacency.get(u, ()):
            if (allowed_set is None or nb in allowed_set) and nb not in dist:
                dist[nb] = d + 1
                q.append(nb)
    return dist


def evaluate_hop_mask(hop_dist: Optional[int], hop_ramp: Sequence[float]) -> float:
    """Map BFS hop distance to an outline thickness multiplier in [0.0, 1.0]."""
    if hop_dist is None or hop_dist < 0 or hop_dist >= len(hop_ramp):
        return 1.0
    return max(0.0, min(1.0, float(hop_ramp[hop_dist])))


def evaluate_bone_weight_mask(
    weight_sum: float, min_weight: float = 0.02, full_weight: float = 0.14
) -> float:
    """Compute smooth attenuation from 1.0 (below min_weight) to 0.0 (at/above full_weight)."""
    if weight_sum >= full_weight:
        return 0.0
    if weight_sum <= min_weight:
        return 1.0
    denom = max(full_weight - min_weight, 1e-6)
    return max(0.0, min(1.0, 1.0 - (weight_sum - min_weight) / denom))


def transfer_shape_key_coords(
    orig_key_coords: Sequence[Sequence[float]],
    outline_vert_offsets: Sequence[Tuple[int, Vec3]],
) -> List[Vec3]:
    """Transfer a single Shape Key's coordinates onto original + extruded outline vertices.

    Every original vertex keeps its exact source shape-key coordinate. Each extruded outline
    vertex `(src_vi, offset)` receives `orig_key_coords[src_vi] + offset`, so relative morph
    deltas `(key - ref_key)` are identical on the base mesh and its inverted-hull shell and
    welded UV seams stay watertight across any morph target weight.
    """
    out: List[Vec3] = [
        (float(c[0]), float(c[1]), float(c[2])) for c in orig_key_coords
    ]
    for src_vi, offset in outline_vert_offsets:
        c = orig_key_coords[src_vi]
        out.append(
            (
                float(c[0]) + float(offset[0]),
                float(c[1]) + float(offset[1]),
                float(c[2]) + float(offset[2]),
            )
        )
    return out


def resolve_width_scale(width_unit: str) -> float:
    """Convert width values authored in centimeters into target Blender scene units.

    - 'cm': 1 Blender unit == 1 cm (typical UE5 cm-scale workflow with --fbx-scale 0.01) -> 1.0
    - 'm':  1 Blender unit == 1 m  (standard Blender meter-scale workflow with --fbx-scale 1.0) -> 0.01
    """
    if width_unit == "cm":
        return 1.0
    if width_unit == "m":
        return 0.01
    raise ValueError(f"Unsupported width_unit {width_unit!r} (expected 'cm' or 'm')")


def validate_config(config: Dict[str, Any]) -> List[str]:
    """Validate an outline builder JSON configuration. Returns a list of errors (empty if valid)."""
    errors: List[str] = []
    if not isinstance(config, dict):
        return ["Outline config root must be a JSON object"]

    wu = config.get("width_unit", DEFAULT_OUTLINE_CONFIG["width_unit"])
    if wu not in ("cm", "m"):
        errors.append(f"width_unit must be 'cm' or 'm', got {wu!r}")

    wt = config.get("weld_tolerance", DEFAULT_OUTLINE_CONFIG["weld_tolerance"])
    if isinstance(wt, bool) or not isinstance(wt, (int, float)) or wt <= 0:
        errors.append("weld_tolerance must be a positive number")

    dw = config.get("default_width", 0.0)
    if isinstance(dw, bool) or not isinstance(dw, (int, float)) or dw < 0:
        errors.append("default_width must be a non-negative number")

    slots = config.get("slots", {})
    if not isinstance(slots, dict):
        errors.append("slots must be an object mapping material slot names/indices to width specs")
    else:
        for slot_key, spec in slots.items():
            if not isinstance(spec, dict):
                errors.append(f"slots.{slot_key} must be an object")
                continue
            w = spec.get("width", 0.0)
            if isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0:
                errors.append(f"slots.{slot_key}.width must be a non-negative number")
            if "weight_r" in spec:
                wr = spec["weight_r"]
                if isinstance(wr, bool) or not isinstance(wr, (int, float)) or not (0.0 <= wr <= 1.0):
                    errors.append(f"slots.{slot_key}.weight_r must be a number in [0.0, 1.0]")
            if "outline_material" in spec:
                om = spec["outline_material"]
                if not isinstance(om, str) or not om.strip():
                    errors.append(f"slots.{slot_key}.outline_material must be a non-empty string")

    ramp = config.get("boundary_hop_ramp", DEFAULT_OUTLINE_CONFIG["boundary_hop_ramp"])
    if not isinstance(ramp, list) or any(
        isinstance(x, bool) or not isinstance(x, (int, float)) or not (0.0 <= x <= 1.0) for x in ramp
    ):
        errors.append("boundary_hop_ramp must be a list of numbers in [0.0, 1.0]")

    prefixes = config.get("mask_bone_prefixes", [])
    if not isinstance(prefixes, list) or any(not isinstance(p, str) for p in prefixes):
        errors.append("mask_bone_prefixes must be a list of strings")

    min_w = config.get("bone_mask_min_weight", 0.02)
    full_w = config.get("bone_mask_full_weight", 0.14)
    if (
        isinstance(min_w, bool)
        or isinstance(full_w, bool)
        or not isinstance(min_w, (int, float))
        or not isinstance(full_w, (int, float))
        or min_w < 0.0
        or full_w <= min_w
    ):
        errors.append("bone_mask_min_weight and bone_mask_full_weight must satisfy 0 <= min < full")

    if "preserve_shape_keys" in config and not isinstance(config["preserve_shape_keys"], bool):
        errors.append("preserve_shape_keys must be a boolean")

    return errors


# ==============================================================================
# Blender 4.x / 5.x Execution Pipeline
# ==============================================================================

def _require_blender() -> None:
    if bpy is None or Vector is None:
        raise RuntimeError(
            "This operation must run inside Blender 4.x/5.x Python ('bpy' module not found)."
        )


def _snapshot_loop_normals(me: Any) -> List[Vec3]:
    """Read custom/split loop normals compatibly across Blender 4.0, 4.1+, and 5.x."""
    loop_count = len(me.loops)
    if hasattr(me, "corner_normals"):
        return [tuple(me.corner_normals[li].vector) for li in range(loop_count)]
    if hasattr(me, "calc_normals_split"):
        me.calc_normals_split()
    return [tuple(me.loops[li].normal) for li in range(loop_count)]


def _resolve_slot_configs(
    slot_names: List[Optional[str]], config: Dict[str, Any]
) -> Dict[int, Dict[str, Any]]:
    """Match config slot entries (by material name or stringified index) to active slot indices."""
    explicit_slots = config.get("slots", {})
    excluded = set(str(x) for x in config.get("exclude_slots", []))
    default_width = float(config.get("default_width", 0.0))

    resolved: Dict[int, Dict[str, Any]] = {}
    for idx, sname in enumerate(slot_names):
        if sname in excluded or str(idx) in excluded:
            continue
        spec = None
        if sname is not None and sname in explicit_slots:
            spec = explicit_slots[sname]
        elif str(idx) in explicit_slots:
            spec = explicit_slots[str(idx)]
        elif default_width > 0.0:
            spec = {"width": default_width}

        if spec is None:
            continue
        if spec.get("enabled", True) is False:
            continue
        width = float(spec.get("width", default_width))
        if width <= 0.0 and not spec.get("allow_zero_width", False):
            continue
        entry: Dict[str, Any] = {
            "width": width,
            "weight_r": float(spec.get("weight_r", -1.0)),
        }
        if isinstance(spec.get("outline_material"), str) and spec["outline_material"].strip():
            entry["outline_material"] = spec["outline_material"].strip()
        resolved[idx] = entry

    # Auto-normalize weight_r across slots if not explicitly specified
    max_width = max((cfg["width"] for cfg in resolved.values()), default=0.0)
    for cfg in resolved.values():
        if cfg["weight_r"] < 0.0:
            cfg["weight_r"] = (cfg["width"] / max_width) if max_width > 1e-9 else 1.0
    return resolved


def _find_target_objects(
    mesh_name: Optional[str], armature_name: Optional[str]
) -> Tuple[Any, Optional[Any]]:
    mesh_objs = [o for o in bpy.data.objects if o.type == "MESH"]
    if not mesh_objs:
        raise RuntimeError("No mesh objects found in scene")

    if mesh_name:
        if mesh_name not in bpy.data.objects or bpy.data.objects[mesh_name].type != "MESH":
            raise RuntimeError(f"Requested mesh object not found: {mesh_name}")
        target_mesh = bpy.data.objects[mesh_name]
    else:
        # Prefer skinned mesh with highest vertex count
        def _score(o: Any) -> Tuple[int, int]:
            has_arm = int(
                (o.parent is not None and o.parent.type == "ARMATURE")
                or any(m.type == "ARMATURE" and m.object is not None for m in o.modifiers)
            )
            return (has_arm, len(o.data.vertices))

        target_mesh = max(mesh_objs, key=_score)

    target_arm = None
    if armature_name:
        if armature_name not in bpy.data.objects or bpy.data.objects[armature_name].type != "ARMATURE":
            raise RuntimeError(f"Requested armature object not found: {armature_name}")
        target_arm = bpy.data.objects[armature_name]
    else:
        if target_mesh.parent is not None and target_mesh.parent.type == "ARMATURE":
            target_arm = target_mesh.parent
        else:
            for mod in target_mesh.modifiers:
                if mod.type == "ARMATURE" and mod.object is not None:
                    target_arm = mod.object
                    break
    return target_mesh, target_arm


def run_blender_outline_build(
    input_path: str,
    output_path: str,
    config: Dict[str, Any],
    mesh_object_name: Optional[str] = None,
    armature_object_name: Optional[str] = None,
    save_blend_path: Optional[str] = None,
    fbx_scale: float = 0.01,
    skip_hygiene_assert: bool = False,
) -> Dict[str, Any]:
    """Execute full non-destructive inverted-hull outline build and FBX export inside Blender."""
    _require_blender()
    merged_cfg = {**DEFAULT_OUTLINE_CONFIG, **config}
    errors = validate_config(merged_cfg)
    if errors:
        raise ValueError("Invalid outline config:\n  - " + "\n  - ".join(errors))

    ext = Path(input_path).suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=input_path)
    elif ext == ".fbx":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=input_path)
    else:
        raise ValueError(f"Unsupported input format '{ext}' (expected .blend or .fbx)")

    obj, arm = _find_target_objects(mesh_object_name, armature_object_name)
    me = obj.data
    preserve_shape_keys = bool(merged_cfg.get("preserve_shape_keys", True))
    has_shape_keys = bool(me.shape_keys and me.shape_keys.key_blocks)
    shape_key_count = len(me.shape_keys.key_blocks) if has_shape_keys else 0
    orig_shape_keys_use_relative = bool(me.shape_keys.use_relative) if has_shape_keys else True
    orig_shape_key_snapshots: List[Dict[str, Any]] = []
    if has_shape_keys and preserve_shape_keys:
        basis_name = me.shape_keys.key_blocks[0].name
        for kb in me.shape_keys.key_blocks:
            flat_co = [0.0] * (len(kb.data) * 3)
            kb.data.foreach_get("co", flat_co)
            kb_coords: List[Vec3] = [
                (flat_co[i], flat_co[i + 1], flat_co[i + 2])
                for i in range(0, len(flat_co), 3)
            ]
            orig_shape_key_snapshots.append(
                {
                    "name": kb.name,
                    "coords": kb_coords,
                    "value": float(kb.value),
                    "slider_min": float(kb.slider_min),
                    "slider_max": float(kb.slider_max),
                    "mute": bool(kb.mute),
                    "vertex_group": str(kb.vertex_group),
                    "relative_key_name": kb.relative_key.name if kb.relative_key else basis_name,
                    "interpolation": str(kb.interpolation),
                }
            )
    elif has_shape_keys and not preserve_shape_keys:
        print(
            f"Warning: mesh '{obj.name}' has {shape_key_count} shape key(s); "
            f"dropping shape keys because preserve_shape_keys=False.",
            file=sys.stderr,
        )
    vg_names = {vg.index: vg.name for vg in obj.vertex_groups}
    orig_slot_names = [s.material.name if s.material else None for s in obj.material_slots]
    slot_cfgs = _resolve_slot_configs(orig_slot_names, merged_cfg)
    if not slot_cfgs:
        raise RuntimeError(
            f"No material slots matched outline config (available slots: {orig_slot_names})"
        )

    orig_vert_count = len(me.vertices)
    orig_poly_count = len(me.polygons)
    orig_loop_count = len(me.loops)

    # Snapshot original geometry byte-for-byte (use Basis shape-key coordinates when shape keys exist
    # so the rebuilt rest mesh matches Basis identically)
    if orig_shape_key_snapshots:
        orig_coords: List[Vec3] = list(orig_shape_key_snapshots[0]["coords"])
    else:
        orig_coords = [(v.co.x, v.co.y, v.co.z) for v in me.vertices]
    orig_v_normals: List[Vec3] = [(v.normal.x, v.normal.y, v.normal.z) for v in me.vertices]
    orig_weights: List[List[Tuple[int, float]]] = [
        [(g.group, g.weight) for g in v.groups] for v in me.vertices
    ]
    orig_poly_verts: List[List[int]] = [list(p.vertices) for p in me.polygons]
    orig_poly_mats: List[int] = [p.material_index for p in me.polygons]
    orig_poly_smooth: List[bool] = [p.use_smooth for p in me.polygons]
    orig_loop_normals: List[Vec3] = _snapshot_loop_normals(me)

    uv_layer_names = [uv.name for uv in me.uv_layers]
    orig_uv_data: Dict[str, List[Tuple[float, float]]] = {}
    for uv_layer in me.uv_layers:
        orig_uv_data[uv_layer.name] = [
            (uv_layer.data[li].uv.x, uv_layer.data[li].uv.y) for li in range(orig_loop_count)
        ]

    color_attr_name = str(merged_cfg.get("color_attribute_name", "Attribute"))
    orig_color_attr = me.color_attributes.get(color_attr_name)
    if orig_color_attr is not None and orig_color_attr.domain == "CORNER":
        orig_loop_colors_srgb = [
            tuple(orig_color_attr.data[li].color_srgb) for li in range(orig_loop_count)
        ]
    else:
        orig_loop_colors_srgb = [(1.0, 1.0, 1.0, 1.0)] * orig_loop_count

    def _sum_bone_weight(vi: int, prefixes: Sequence[str]) -> float:
        total = 0.0
        for gi, w in orig_weights[vi]:
            bn = vg_names.get(gi, "")
            if any(bn.startswith(p) for p in prefixes):
                total += w
        return total

    # Optional small interior island exclusion (e.g., teeth, tongue, floating brow cards)
    excluded_verts_by_slot: Dict[int, Set[int]] = defaultdict(set)
    small_cfg = merged_cfg.get("exclude_small_islands", {})
    if isinstance(small_cfg, dict) and small_cfg.get("enabled", False):
        target_small_slots = set(str(x) for x in small_cfg.get("slots", []))
        max_verts = int(small_cfg.get("max_verts", 45))
        island_bone_prefixes = list(small_cfg.get("bone_prefixes", []))
        for slot_idx in slot_cfgs:
            sname = orig_slot_names[slot_idx]
            if target_small_slots and (sname not in target_small_slots and str(slot_idx) not in target_small_slots):
                continue
            spolys = [orig_poly_verts[pi] for pi, mi in enumerate(orig_poly_mats) if mi == slot_idx]
            sverts = {v for vs in spolys for v in vs}
            adj = build_vertex_adjacency(spolys)
            islands = find_connected_components(sverts, adj)
            for comp in islands[1:]:  # never exclude the largest primary island
                if len(comp) > max_verts:
                    continue
                if island_bone_prefixes:
                    if any(_sum_bone_weight(v, island_bone_prefixes) > 0.05 for v in comp):
                        excluded_verts_by_slot[slot_idx].update(comp)
                else:
                    excluded_verts_by_slot[slot_idx].update(comp)

    # Compute angle-weighted welded smooth normals per outlined slot
    weld_tol = float(merged_cfg["weld_tolerance"])
    slot_smooth_normals: Dict[Tuple[int, int], Vec3] = {}
    slot_boundary_hops: Dict[int, Dict[int, int]] = {}
    boundary_mask_slots = set(str(x) for x in merged_cfg.get("boundary_mask_slots", []))
    hop_ramp = [float(x) for x in merged_cfg.get("boundary_hop_ramp", [0.0, 0.0, 0.20, 0.60])]

    for slot_idx in slot_cfgs:
        excl = excluded_verts_by_slot[slot_idx]
        spolys = [
            orig_poly_verts[pi]
            for pi, mi in enumerate(orig_poly_mats)
            if mi == slot_idx and not any(v in excl for v in orig_poly_verts[pi])
        ]
        normals_map = compute_angle_weighted_welded_normals(
            orig_coords, spolys, weld_tolerance=weld_tol, fallback_normals=orig_v_normals
        )
        for vi, nrm in normals_map.items():
            slot_smooth_normals[(slot_idx, vi)] = nrm

        sname = orig_slot_names[slot_idx]
        if sname in boundary_mask_slots or str(slot_idx) in boundary_mask_slots:
            adj = build_vertex_adjacency(spolys)
            bverts = find_open_boundary_vertices(spolys)
            slot_boundary_hops[slot_idx] = bfs_hops(
                bverts, adj, max_hops=max(len(hop_ramp), 1)
            )

    # Compute per-vertex outline mask in [0.0, 1.0]
    mask_prefixes = list(merged_cfg.get("mask_bone_prefixes", []))
    bone_min_w = float(merged_cfg.get("bone_mask_min_weight", 0.02))
    bone_full_w = float(merged_cfg.get("bone_mask_full_weight", 0.14))
    vert_mask: Dict[Tuple[int, int], float] = {}

    for slot_idx in slot_cfgs:
        excl = excluded_verts_by_slot[slot_idx]
        bhops = slot_boundary_hops.get(slot_idx)
        slot_verts = {
            v for pi, mi in enumerate(orig_poly_mats) if mi == slot_idx for v in orig_poly_verts[pi]
        }
        for vi in slot_verts:
            if vi in excl:
                vert_mask[(slot_idx, vi)] = 0.0
                continue
            m = 1.0
            if mask_prefixes and orig_weights[vi]:
                w_sum = _sum_bone_weight(vi, mask_prefixes)
                m = min(m, evaluate_bone_weight_mask(w_sum, bone_min_w, bone_full_w))
            if bhops is not None and vi in bhops:
                m = min(m, evaluate_hop_mask(bhops[vi], hop_ramp))
            vert_mask[(slot_idx, vi)] = max(0.0, min(1.0, m))

    # Create or reuse default and optional per-slot outline material slots
    default_outline_mat_name = str(merged_cfg.get("outline_material_name", "MI_Char_Outline"))

    def _get_or_create_outline_material(mat_name: str) -> Any:
        if mat_name in bpy.data.materials:
            mat_ol = bpy.data.materials[mat_name]
        else:
            mat_ol = bpy.data.materials.new(name=mat_name)
        mat_ol.use_backface_culling = True
        if getattr(bpy.app, "version", (4, 0, 0)) < (5, 0, 0):
            mat_ol.use_nodes = True
        nt = mat_ol.node_tree
        nt.nodes.clear()
        out_node = nt.nodes.new("ShaderNodeOutputMaterial")
        em_node = nt.nodes.new("ShaderNodeEmission")
        em_node.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        em_node.inputs["Strength"].default_value = 1.0
        nt.links.new(em_node.outputs["Emission"], out_node.inputs["Surface"])
        return mat_ol

    outline_mat_name_to_slot: Dict[str, int] = {}
    slot_to_outline_mat_idx: Dict[int, int] = {}
    for slot_idx in sorted(slot_cfgs.keys()):
        target_mat_name = str(slot_cfgs[slot_idx].get("outline_material") or default_outline_mat_name)
        if target_mat_name not in outline_mat_name_to_slot:
            mat_ol = _get_or_create_outline_material(target_mat_name)
            ol_slot_idx = len(obj.material_slots)
            obj.data.materials.append(mat_ol)
            outline_mat_name_to_slot[target_mat_name] = ol_slot_idx
        slot_to_outline_mat_idx[slot_idx] = outline_mat_name_to_slot[target_mat_name]

    outline_slot_index = next(iter(outline_mat_name_to_slot.values()))

    # Build flipped-winding inverted-hull geometry
    width_scale = resolve_width_scale(str(merged_cfg.get("width_unit", "cm")))
    seam_tuck = float(merged_cfg.get("seam_tuck", 0.0)) * width_scale
    new_coords: List[Vec3] = []
    outline_vert_offsets: List[Tuple[int, Vec3]] = []
    new_weights: List[List[Tuple[int, float]]] = []
    new_polys_verts: List[List[int]] = []
    new_polys_mats: List[int] = []
    new_polys_smooth: List[bool] = []
    new_uv_data: Dict[str, List[Tuple[float, float]]] = {name: [] for name in uv_layer_names}
    new_loop_normals: List[Vec3] = []
    new_loop_colors_srgb: List[Tuple[float, float, float, float]] = []

    src_to_new_vi: Dict[Tuple[int, int], int] = {}
    outline_polys_by_slot: Dict[str, int] = defaultdict(int)
    omitted_masked_polys = 0

    for pi in range(orig_poly_count):
        mi = orig_poly_mats[pi]
        if mi not in slot_cfgs:
            continue
        vs = orig_poly_verts[pi]
        if any(v in excluded_verts_by_slot[mi] for v in vs):
            omitted_masked_polys += 1
            continue
        masks = [vert_mask[(mi, v)] for v in vs]
        if all(mk <= 0.001 for mk in masks):
            omitted_masked_polys += 1
            continue

        cfg = slot_cfgs[mi]
        width = cfg["width"] * width_scale
        weight_r_base = cfg["weight_r"]
        src_loops = list(me.polygons[pi].loop_indices)

        poly_new_vs: List[int] = []
        poly_new_uvs: Dict[str, List[Tuple[float, float]]] = {name: [] for name in uv_layer_names}
        poly_new_normals: List[Vec3] = []
        poly_new_cols: List[Tuple[float, float, float, float]] = []

        for vi, src_li in zip(vs, src_loops):
            key = (mi, vi)
            mk = vert_mask[key]
            n_smooth = slot_smooth_normals[key]
            if key not in src_to_new_vi:
                new_vi = orig_vert_count + len(new_coords)
                src_to_new_vi[key] = new_vi
                push = seam_tuck if mk <= 0.001 else (width * mk)
                offset: Vec3 = (n_smooth[0] * push, n_smooth[1] * push, n_smooth[2] * push)
                co = orig_coords[vi]
                new_coords.append((co[0] + offset[0], co[1] + offset[1], co[2] + offset[2]))
                outline_vert_offsets.append((vi, offset))
                new_weights.append(orig_weights[vi])
            else:
                new_vi = src_to_new_vi[key]

            poly_new_vs.append(new_vi)
            for uv_name in uv_layer_names:
                poly_new_uvs[uv_name].append(orig_uv_data[uv_name][src_li])
            # Store -N_smooth on flipped loops so -VertexNormalWS in UE5 is the skinned smooth push vector
            poly_new_normals.append((-n_smooth[0], -n_smooth[1], -n_smooth[2]))
            r_val = max(0.0, min(1.0, weight_r_base * mk))
            g_val = max(0.0, min(1.0, n_smooth[0] * 0.5 + 0.5))
            b_val = max(0.0, min(1.0, n_smooth[1] * 0.5 + 0.5))
            a_val = max(0.0, min(1.0, n_smooth[2] * 0.5 + 0.5))
            poly_new_cols.append((r_val, g_val, b_val, a_val))

        # Flip face winding for inverted hull backface rendering
        new_polys_verts.append(list(reversed(poly_new_vs)))
        new_polys_mats.append(slot_to_outline_mat_idx[mi])
        new_polys_smooth.append(True)
        for uv_name in uv_layer_names:
            new_uv_data[uv_name].extend(reversed(poly_new_uvs[uv_name]))
        new_loop_normals.extend(reversed(poly_new_normals))
        new_loop_colors_srgb.extend(reversed(poly_new_cols))
        slot_label = orig_slot_names[mi] or str(mi)
        outline_polys_by_slot[slot_label] += 1

    # Rebuild mesh datablock preserving original slots byte-for-byte
    all_coords = orig_coords + new_coords
    all_polys = orig_poly_verts + new_polys_verts
    all_mats = orig_poly_mats + new_polys_mats
    all_smooth = orig_poly_smooth + new_polys_smooth
    all_normals = orig_loop_normals + new_loop_normals
    all_colors_srgb = orig_loop_colors_srgb + new_loop_colors_srgb
    all_weights = orig_weights + new_weights

    new_me = bpy.data.meshes.new(name=me.name + "_Outline_tmp")
    new_me.from_pydata(all_coords, [], all_polys)
    new_me.update()

    for slot in obj.material_slots:
        new_me.materials.append(slot.material)
    new_me.polygons.foreach_set("material_index", all_mats)
    new_me.polygons.foreach_set("use_smooth", all_smooth)

    for uv_name in uv_layer_names:
        uv_layer = new_me.uv_layers.new(name=uv_name)
        uv_flat: List[float] = []
        for u, v in orig_uv_data[uv_name] + new_uv_data[uv_name]:
            uv_flat.extend((u, v))
        uv_layer.data.foreach_set("uv", uv_flat)

    if merged_cfg.get("write_vertex_color", True):
        col_attr = new_me.color_attributes.new(
            name=color_attr_name, type="BYTE_COLOR", domain="CORNER"
        )
        for li, rgba in enumerate(all_colors_srgb):
            col_attr.data[li].color_srgb = rgba

    if merged_cfg.get("write_split_normals", True):
        new_me.normals_split_custom_set(all_normals)
    new_me.update()

    # Preserve exact vertex group ordering across Blender 4.x and 5.x mesh swap
    orig_vg_names = [vg.name for vg in obj.vertex_groups]
    old_me = obj.data
    old_name = old_me.name
    obj.data = new_me
    bpy.data.meshes.remove(old_me)
    new_me.name = old_name

    if orig_vg_names:
        for vg_name in orig_vg_names:
            if vg_name not in obj.vertex_groups:
                obj.vertex_groups.new(name=vg_name)
        vg_by_idx = {vg.index: vg for vg in obj.vertex_groups}
        for vi, wlist in enumerate(all_weights):
            for gi, w in wlist:
                vg_by_idx[gi].add([vi], w, "REPLACE")

    # Restore all Shape Keys / Morph Targets (ARKit / VRChat visemes) and transfer deltas to outline shell
    shape_keys_preserved = 0
    if orig_shape_key_snapshots:
        created_kbs: Dict[str, Any] = {}
        for snap_idx, snap in enumerate(orig_shape_key_snapshots):
            kb = obj.shape_key_add(name=snap["name"], from_mix=False)
            if snap_idx == 0 and obj.data.shape_keys is not None:
                obj.data.shape_keys.use_relative = orig_shape_keys_use_relative
            transferred = transfer_shape_key_coords(snap["coords"], outline_vert_offsets)
            flat_out: List[float] = []
            for x, y, z in transferred:
                flat_out.extend((x, y, z))
            kb.data.foreach_set("co", flat_out)
            kb.slider_min = snap["slider_min"]
            kb.slider_max = snap["slider_max"]
            kb.value = snap["value"]
            kb.mute = snap["mute"]
            if snap["vertex_group"] and snap["vertex_group"] in obj.vertex_groups:
                kb.vertex_group = snap["vertex_group"]
            try:
                kb.interpolation = snap["interpolation"]
            except Exception:
                pass
            created_kbs[snap["name"]] = kb
        for snap in orig_shape_key_snapshots:
            rel_name = snap["relative_key_name"]
            if rel_name in created_kbs:
                created_kbs[snap["name"]].relative_key = created_kbs[rel_name]
        obj.data.update()
        shape_keys_preserved = len(created_kbs)
    shape_keys_dropped = shape_key_count - shape_keys_preserved

    # Rig hygiene verification
    unweighted = 0
    over4 = 0
    unnorm = 0
    if orig_vg_names:
        for v in obj.data.vertices:
            gs = [g for g in v.groups if g.weight > 1e-6]
            if not gs:
                unweighted += 1
            if len(gs) > 4:
                over4 += 1
            s = sum(g.weight for g in gs)
            if gs and abs(s - 1.0) > 1e-3:
                unnorm += 1
        if not skip_hygiene_assert and (unweighted > 0 or over4 > 0 or unnorm > 0):
            raise RuntimeError(
                f"Mesh skinning hygiene check failed: unweighted={unweighted}, >4={over4}, unnormalized={unnorm}"
            )

    if save_blend_path:
        Path(save_blend_path).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=save_blend_path)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    if arm is not None:
        arm.select_set(True)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = arm if arm is not None else obj

    obj_types = {"ARMATURE", "MESH"} if arm is not None else {"MESH"}
    bpy.ops.export_scene.fbx(
        filepath=output_path,
        use_selection=True,
        object_types=obj_types,
        global_scale=float(fbx_scale),
        apply_unit_scale=True,
        apply_scale_options="FBX_SCALE_NONE",
        use_space_transform=True,
        bake_space_transform=False,
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
        use_tspace=True,
        colors_type="SRGB",
        add_leaf_bones=False,
        primary_bone_axis="Y",
        secondary_bone_axis="X",
        armature_nodetype="NULL",
        bake_anim=False,
        path_mode="AUTO",
    )

    return {
        "mesh_object": obj.name,
        "armature_object": arm.name if arm is not None else None,
        "bones": len(arm.data.bones) if arm is not None else 0,
        "orig_verts": orig_vert_count,
        "orig_polys": orig_poly_count,
        "outline_verts_added": len(new_coords),
        "outline_polys_added": len(new_polys_verts),
        "omitted_masked_polys": omitted_masked_polys,
        "total_verts": len(obj.data.vertices),
        "total_polys": len(obj.data.polygons),
        "outline_polys_by_slot": dict(outline_polys_by_slot),
        "material_slots": [s.material.name if s.material else None for s in obj.material_slots],
        "width_unit": str(merged_cfg.get("width_unit", "cm")),
        "shape_keys_preserved": shape_keys_preserved,
        "shape_keys_dropped": shape_keys_dropped,
        "unweighted_verts": unweighted,
        "over4_verts": over4,
        "unnormalized_verts": unnorm,
        "output_fbx": output_path,
        "output_fbx_bytes": os.path.getsize(output_path),
    }


def _extract_cli_argv(raw_argv: Sequence[str]) -> List[str]:
    if "--" in raw_argv:
        idx = list(raw_argv).index("--")
        return list(raw_argv[idx + 1 :])
    return list(raw_argv[1:])


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    args_list = list(argv) if argv is not None else _extract_cli_argv(sys.argv)
    parser = argparse.ArgumentParser(
        description="Build watertight inverted-hull outlines for UE 5.4 in Blender 4.x/5.x."
    )
    parser.add_argument("--input", required=True, help="Input .blend or .fbx path (read-only).")
    parser.add_argument("--output", required=True, help="Output UE5-ready .fbx path.")
    parser.add_argument("--config", default=None, help="Optional JSON configuration file.")
    parser.add_argument("--mesh-object", default=None, help="Target mesh object name (auto-detected if omitted).")
    parser.add_argument("--armature-object", default=None, help="Target armature object name (auto-detected if omitted).")
    parser.add_argument("--outline-material-name", default=None, help="Override outline material slot name.")
    parser.add_argument(
        "--width-unit",
        choices=("cm", "m"),
        default=None,
        help="Blender scene unit scale ('cm' for UE5 cm rigs, 'm' for standard Blender meter rigs).",
    )
    parser.add_argument("--default-width", type=float, default=None, help="Override default outline extrusion width (in cm).")
    parser.add_argument("--save-blend", default=None, help="Optional path to save a separate working .blend file.")
    parser.add_argument("--fbx-scale", type=float, default=0.01, help="FBX global export scale (default: 0.01).")
    parser.add_argument("--stats-json", default=None, help="Optional path to write JSON build metrics.")
    parser.add_argument(
        "--skip-hygiene-assert",
        action="store_true",
        help="Do not fail on unweighted / >4-influence / unnormalized vertices.",
    )
    return parser.parse_args(args_list)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    config: Dict[str, Any] = {}
    if args.config:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.outline_material_name:
        config["outline_material_name"] = args.outline_material_name
    if args.width_unit:
        config["width_unit"] = args.width_unit
    if args.default_width is not None:
        config["default_width"] = args.default_width

    stats = run_blender_outline_build(
        input_path=args.input,
        output_path=args.output,
        config=config,
        mesh_object_name=args.mesh_object,
        armature_object_name=args.armature_object,
        save_blend_path=args.save_blend,
        fbx_scale=args.fbx_scale,
        skip_hygiene_assert=args.skip_hygiene_assert,
    )
    if args.stats_json:
        out_stats = Path(args.stats_json)
        out_stats.parent.mkdir(parents=True, exist_ok=True)
        out_stats.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
