# Troubleshooting Guide

Quick symptom -> root cause -> fix reference for **CrossShade-UE5** across Unreal Engine 5 (`5.0–5.9`, Legacy & Substrate, plus UE 5.4 `PCD3D_SM5` inline cooking), Unity/VRChat `.mat` conversion, MRO/normal texture prep, and Blender inverted-hull outlines.

---

## 1. Materials Render as Checkerboard `WorldGridMaterial` in SM5 / DX12 Runtimes

- **Symptom:** Custom `M_CrossShade_*` materials look fine in the UE 5.4 Editor viewport, but fall back to the gray checkerboard `WorldGridMaterial` in a packaged SM5 DX12/DX11 build or add-on content pack.
- **Root Cause:** Either (a) the project cooked `PCD3D_SM6` bytecode while the target runtime runs Feature Level `SM5`, (b) `bShareMaterialShaderCode=True` stripped shader bytecode into an external `ShaderArchive-*.ushaderbytecode` that the runtime did not mount, or (c) a texture had `VirtualTextureStreaming = True` on a non-VT runtime.
- **Fix:**
  1. Remove `PCD3D_SM6` and force `PCD3D_SM5` in `Config/DefaultEngine.ini`, set `r.VirtualTextures=False`, and set `bShareMaterialShaderCode=False` in `Config/DefaultGame.ini` (exact INI blocks in [`docs/sm5-inline-cooking.md`](sm5-inline-cooking.md)).
  2. Re-cook and run the automated auditor before packaging:
     ```bash
     python tools/audit_cooked_sm5.py \
       --materials-dir path/to/Saved/Cooked/Windows/MyProject/Content/.../Materials \
       --cooked-root path/to/Saved/Cooked/Windows/MyProject
     ```
  3. Confirm exit code `0` (`SM5=1, SM6=0` on all 4 Masters, `SM5=0, SM6=0` on all `MI_*`, and `0` `ShaderArchive` files).

---

## 2. `EyeAdaptationInverse` Connection Fails Silently in UE5 Editor Python

- **Symptom:** Custom material builder scripts fail to connect emissive output into `MaterialExpressionEyeAdaptationInverse`, or `connect_material_expressions(..., "LightValue")` returns `False` without raising an exception, leaving `MP_EMISSIVE_COLOR` black or uncompensated.
- **Root Cause:** Across Unreal Engine 5.4–5.9's Python bindings, `unreal.MaterialEditingLibrary.connect_material_expressions` rejects `"LightValue"` (returning `False` silently; UE 5.9 names the underlying input `"LightValueInput"`), whereas passing `""` (empty string) connects the primary input cleanly across UE 5.0–5.9.
- **Fix:** Always pass `""` as the destination pin name and assert every `connect_material_expressions` boolean return value (as implemented in [`ue5/build_materials.py`](../ue5/build_materials.py)).

---

## 3. Normal Map Lighting Looks Inverted / Inside-Out from Unity

- **Symptom:** Seams, wrinkles, and beveled ridges imported from a Unity/VRChat avatar look recessed instead of raised (or vice versa) under directional lights and cel shading in Unreal Engine 5.
- **Root Cause:** Unity tangent-space normal maps follow the **OpenGL (`+Y` up)** green-channel convention, while Unreal Engine 5 expects **DirectX (`-Y` down)**.
- **Fix (choose one — do not apply both):**
  - **At UE5 import time (non-destructive):** Set `"flip_green_channel": true` on the normal map entry inside `"textures_to_import"` in your preset JSON (`ue5/build_materials.py` sets Unreal's `flip_green_channel` property automatically), or check **Flip Green Channel** in UE5's Texture Editor.
  - **Offline PNG conversion (zero dependencies):**
    ```bash
    python tools/pack_mro.py --flip-normal-y Normal_GL.png --normal-output Normal_DX.png
    ```

---

## 4. Surfaces Look Semi-Metallic or Plastic When Omitting an `MRO` Texture

- **Symptom:** Skin, cloth, or fur materials appear unexpectedly glossy or metallic (`Metallic = 0.5`) when no packed `MRO` map is assigned.
- **Root Cause:** UE5's built-in `/Engine/EngineMaterials/BaseFlattenLinearColor` fallback texture stores linear `(0.5, 0.5, 0.5)`. If `UseMRO` is set to `1.0` without binding a real `MRO` texture (or if a legacy material samples `MRO` unconditionally), UE5 reads `Metallic = 0.5, Roughness = 0.5, AO = 0.5`.
- **Fix:**
  - Leave `UseMRO = 0.0` (the default) on any Material Instance without an `MRO` texture so `M_CrossShade_Surface` and `M_CrossShade_Masked` cleanly use scalar `MetallicValue = 0.0`, `RoughnessValue = 0.5`, and `AO = 1.0`.
  - When you do have Metallic, Smoothness/Roughness, or AO maps, pack them offline into a linear 8-bit RGB PNG (`R=Metallic, G=Roughness, B=AO`) with `tools/pack_mro.py`, bind `MRO`, and set `UseMRO = 1.0`. *(Note: Mochie Standard's `_PackedMap` defaults to `R=AO, G=Rough, B=Metal` — pass `--metallic-channel b --roughness-channel g --ao-channel r` when packing from a Mochie packed map.)*

---

## 5. MatCap Reflections Are Upside-Down, Sideways, or Flicker Straight Overhead

- **Symptom:** Sky/studio MatCap highlights appear inverted vertically, horizontally mirrored when orbiting the camera, or produce black/NaN pixels when the camera looks straight up or down.
- **Root Cause:** Direct ports of Unity right-handed Y-up MatCap formulas ignore UE5's **left-handed Z-up** coordinates (`+X` forward, `+Y` right, `+Z` up) and **top-down Texture2D V coordinates** (`V = 0` at top).
- **Fix:**
  - Use the canonical `MATCAP_UV` block in [`ue5/hlsl/crossshade_visor_matcap.hlsl`](../ue5/hlsl/crossshade_visor_matcap.hlsl), which computes `worldViewRight = normalize(cross(vv, worldViewUp))`, flips V (`0.5 - dot(worldViewUp, vn) * 0.5`), and guards zenith/nadir poles (`abs(vv.z) < 0.999`).
  - Set `Address X = Clamp` and `Address Y = Clamp` (`"clamp": true` in `textures_to_import`) on MatCap and 1D Ramp textures so edge UVs never wrap.

---

## 6. Blender Inverted-Hull Outlines Crack, Balloon, Smear Facial Features, or Missing Morph Targets

- **Symptom A — Cracks/gaps along UV seams or hard edges:** Standard Blender Solidify / per-loop normal extrusion pushes split vertices in different directions.
  - **Fix:** Use [`blender/build_inverted_hull_outline.py`](../blender/build_inverted_hull_outline.py), which computes **angle-weighted welded smooth normals** across coincident vertices (`weld_tolerance`) before extrusion. Increase `weld_tolerance` slightly if micro-seams remain.
- **Symptom B — Outlines are 100× too thick (ballooning) or 100× too thin (invisible):**
  - **Fix:** Match `--width-unit` and `--fbx-scale` to your Blender scene scale:
    - UE5 cm-scale rig (~170–200 Blender units tall): `--width-unit cm --fbx-scale 0.01`
    - Standard Blender meter-scale rig (~1.7–2.0 units tall): `--width-unit m --fbx-scale 1.0`
- **Symptom C — Dark ink blobs over eyes, eyelids, mouth, teeth, or open garment hems:**
  - **Fix:** Add eye/glass/lash slots to `"exclude_slots"`, tune `"mask_bone_prefixes"` (e.g. eyelid/lip/jaw bone prefixes), adjust `"boundary_hop_ramp"` for open-edge fade-outs, and keep `"exclude_small_islands": { "enabled": true, ... }` in `outline_config.json`.
- **Symptom D — Shape Keys / Morph Targets (ARKit / VRChat Visemes) are missing in Unreal Engine 5:**
  - **Root Cause:** `blender/build_inverted_hull_outline.py` preserves all Blender Shape Keys and transfers morph deltas onto extruded outline vertices natively by default (`"preserve_shape_keys": true`), exporting FBX with `use_mesh_modifiers=False`. Morph targets only go missing if `"preserve_shape_keys": false` was set, if the mesh was manually re-exported from Blender with **Apply Modifiers** enabled, or if **Import Morph Targets** was left unchecked in UE5's FBX import dialog.
  - **Fix:** Confirm `"preserve_shape_keys": true` in your outline config (check `"shape_keys_preserved"` vs `"shape_keys_dropped"` in the script's stats JSON output), keep **Apply Modifiers** disabled when exporting FBX from Blender, and enable **Import Morph Targets** when importing into Unreal Engine 5.

---

## 7. Cutout Eyelashes, Hair Cards, Lace, or Two-Sided Skirts Look Opaque or Disappear from Behind

- **Symptom:** Alpha-masked eyelashes/hair cards show solid black rectangles around transparent edges, or thin capes/skirts become invisible when viewed from the back.
- **Root Cause:** The Material Instance was parented to `M_CrossShade_Surface` (`BLEND_Opaque`, `TwoSided = False`) instead of `M_CrossShade_Masked`.
- **Fix:**
  - Route cutout and two-sided materials to `"master": "masked"` (`M_CrossShade_Masked`, `BLEND_Masked`, `TwoSided = True`, `0` static switches) — [`tools/extract_unity_mat_preset.py`](../tools/extract_unity_mat_preset.py) does this automatically for Cutout shaders and explicit `_Cull: 0` materials.
  - Set `AlphaCutoff` to your desired clip threshold (e.g. `0.4–0.5` for eyelashes/hair cards) or **`0.0`** for 100% opaque two-sided capes/cloth with zero alpha clipping. See [`ue5/examples/preset_masked_cutout.json`](../ue5/examples/preset_masked_cutout.json).

---

## 8. Substrate vs. Legacy Material Backend Mismatches & Headless `-nullrhi` (UE 5.7–5.9)

- **Symptom A — Forcing `"material_backend": "legacy"` or `"substrate"` raises a `RuntimeError`, or custom Substrate graphs render empty / emit `FXC error X3508` diagnostics:**
  - **Root Cause:** In UE 5.7–5.9, Blank and Game templates still default to `r.Substrate = 0` (Legacy), whereas ArchVis/Automotive/PhotoStudio templates enable `r.Substrate = True`. When `r.Substrate = 0`, `MP_FRONT_MATERIAL` is ignored; when `r.Substrate = 1`, legacy root pins trigger auto-conversion fallback diagnostics (`error X3508`) under `PCD3D_SM5`.
  - **Fix:** Leave `"material_backend": "auto"` (the default in `schemas/preset.schema.json` and `ue5/build_materials.py`) or pass `--material-backend auto` on the CLI so `build_materials.py` inspects `r.Substrate` at runtime and wires native `SubstrateSlabBSDF` / `SubstrateUnlitBSDF` (`r.Substrate=1`) or `MSM_DefaultLit` / `MSM_Unlit` (`r.Substrate=0`) automatically. To toggle Substrate at the project level, set `r.Substrate=True` or `r.Substrate=False` under `[/Script/Engine.RendererSettings]` in `Config/DefaultEngine.ini`.
- **Symptom B — `RuntimeError: Cannot compile material ... this editor has no renderer` during headless `UnrealEditor-Cmd.exe` runs:**
  - **Root Cause:** Passing `-nullrhi` disables Unreal's shader RHI, causing `MaterialEditingLibrary.recompile_material()` to fail in UE 5.9+.
  - **Fix:** Omit `-nullrhi` when running `-ExecutePythonScript="ue5/build_materials.py ..."` (use `-stdout -utf8output -unattended -nop4`).

---

## 9. UE5 Python API Quirks (`MP_WorldPositionOffset`, Output Log `sys.argv`, Blank Level Lighting)

- **`MP_WorldPositionOffset` is hidden from Editor Python (`UMETA(Hidden)`):** `ue5/build_materials.py` intentionally builds pre-extruded zero-WPO `M_CrossShade_Outline`. If you want dynamic camera-distance outline thickness scaling, wire the `OPTIONAL_OUTLINE_WPO` snippet from [`ue5/hlsl/crossshade_outline.hlsl`](../ue5/hlsl/crossshade_outline.hlsl) manually in UE5's Material Editor GUI (set `WorldPosition` node to **Exclude All Shader Offsets**).
- **`argparse` error when running `exec()` inside Unreal Editor's Output Log (Python) console:** Unreal passes engine flags inside `sys.argv`. Reset `sys.argv = ["build_materials.py"]` before calling `exec(...)` as shown in the GUI Quickstart in [`README.md`](../README.md).
- **Lighting looks stuck or dark in a blank preview level / character menu:** Without an active `DirectionalLightComponent` (`bAtmosphereSunLight = True`), `M_CrossShade_Surface` and `M_CrossShade_Masked` automatically fall back to `FallbackLightDir` (`Local -> World`). Adjust `FallbackLightDir` and `OverallBrightness` on the Material Instance to tune menu/preview lighting.
- **Preset validation errors about Virtual Textures in a standard UE5 project:** Set `"require_no_virtual_textures": false` in your preset JSON if your project intentionally uses Virtual Texturing.
