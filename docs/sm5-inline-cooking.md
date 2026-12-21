# UE 5.4 `PCD3D_SM5`-Only Inline Shader Cooking Guide

> **Scope:** CrossShade-UE5 supports **Unreal Engine 5.0–5.9** across standard DX12 `PCD3D_SM6`, Virtual Texturing, and UE 5.7–5.9 **Substrate** projects out of the box (see [`docs/reference.md`](reference.md)). This guide specifically covers **Legacy (`r.Substrate=False`) `PCD3D_SM5`-only inline shader cooking**, verified end-to-end on **UE 5.4.4**.

Many shipping Unreal Engine 5.4 titles and lightweight standalone builds target **Shader Model 5 (`PCD3D_SM5`) exclusively** (both DX11 and DX12 SM5), disable Virtual Texturing and Nanite, and load add-on content packs without merging an external shared shader library (`ShaderArchive-*.ushaderbytecode`).

This guide documents the verified UE 5.4 project settings and asset authoring rules required to cook `CrossShade-UE5` `UMaterial` assets that embed self-contained **inline `PCD3D_SM5` shaders** with zero SM6 artifacts and zero missing runtime dependencies.

---

## 1. Force `PCD3D_SM5`-Only Shader Compilation (`DefaultEngine.ini`)

By default, new UE 5.4 Windows projects target `PCD3D_SM6` on DirectX 12. If a target runtime runs DX12 at Feature Level SM5 (or DX11 SM5), cooking `PCD3D_SM6`-only shader maps causes custom materials to fall back to the checkerboard `WorldGridMaterial` at runtime.

Update `Config/DefaultEngine.ini` under `[/Script/WindowsTargetPlatform.WindowsTargetSettings]`:

```ini
[/Script/WindowsTargetPlatform.WindowsTargetSettings]
DefaultGraphicsRHI=DefaultGraphicsRHI_DX12
-D3D12TargetedShaderFormats=PCD3D_SM6
+D3D12TargetedShaderFormats=PCD3D_SM5
-D3D11TargetedShaderFormats=PCD3D_SM5
+D3D11TargetedShaderFormats=PCD3D_SM5
```

> **Tip:** Removing `PCD3D_SM6` rather than shipping both SM5 and SM6 cuts cooked `.uexp` shader payload sizes roughly in half and avoids SM6-only bytecode checks.

---

## 2. Embed Inline Shaders (`bShareMaterialShaderCode=False`)

When `bShareMaterialShaderCode=True` (the default in packaged games), UE 5.4 strips compiled shader bytecode out of individual `M_*.uexp` files into a monolithic `ShaderArchive-<Project>-PCD3D_SM5.ushaderbytecode`. Add-on content packs loaded into an existing executable generally **cannot** mount a conflicting global shader archive safely.

Set the following in `Config/DefaultGame.ini` (or `Config/DefaultEngine.ini` under `[/Script/UnrealEd.ProjectPackagingSettings]`):

```ini
[/Script/UnrealEd.ProjectPackagingSettings]
bShareMaterialShaderCode=False
```

With `bShareMaterialShaderCode=False`:
- Each custom `UMaterial` embeds its own Oodle-compressed `FMaterialShaderMap` directly inside its cooked `.uexp` file.
- Verified UE 5.4.4 cooked `.uexp` footprints (`PCD3D_SM5`-only, `0` static switches):
  - `M_CrossShade_Surface.uexp` (`MSM_DefaultLit`, `BLEND_Opaque`, `TwoSided=False`, SkeletalMesh): **77.1 KB** (`77,068` bytes)
  - `M_CrossShade_Masked.uexp` (`MSM_DefaultLit`, `BLEND_Masked`, `TwoSided=True`, SkeletalMesh): **129.0 KB** (`128,983` bytes — larger than `M_CrossShade_Surface` because `BLEND_Masked` also compiles alpha-tested depth-only and shadow-depth pixel shaders, `0` VT samples)
  - `M_CrossShade_Visor.uexp` (`MSM_Unlit`, `BLEND_Translucent`, `TwoSided=False`, SkeletalMesh): **22.9 KB** (`22,939` bytes)
  - `M_CrossShade_Outline.uexp` (`MSM_Unlit`, `BLEND_Opaque`, `TwoSided=False`, SkeletalMesh): **17.1 KB** (`17,067` bytes)
- Total combined shader footprint for all **4 Master Materials** is **~246.1 KB** (`246,057` bytes).

---

## 3. Disable Virtual Textures & Nanite (`VT=False`)

If the target UE 5.4 runtime has Virtual Texturing disabled, cooking a texture with `VirtualTextureStreaming = True` (or a material with `SAMPLERTYPE_VirtualColor`) will fail to render or crash texture binding.

1. In `Config/DefaultEngine.ini` under `[/Script/Engine.RendererSettings]`:
   ```ini
   [/Script/Engine.RendererSettings]
   r.VirtualTextures=False
   r.VT.EnableAutoImport=False
   r.Nanite.ProjectEnabled=False
   ```
2. On every imported `UTexture2D` (albedo, MRO, normals, ramps, and MatCap textures), verify:
   - `virtual_texture_streaming = False`
   - `srgb = True` for Color / Emissive / Ramp / MatCap maps (`TC_Default`)
   - `srgb = False` for Linear packed `MRO` masks (`TC_Default` or `TC_Masks`)
   - `TC_Normalmap` (`srgb = False`) for tangent-space normal maps. For Unity OpenGL (`+Y`) normal maps imported into UE5 (DirectX `-Y`), set `"flip_green_channel": true` on the texture entry in your `build_materials.py` preset JSON (sets Unreal's `flip_green_channel` texture property at import time), or pre-invert the PNG offline via `python tools/pack_mro.py --flip-normal-y Normal_GL.png --normal-output Normal_DX.png`.
   - `address_x = TA_CLAMP`, `address_y = TA_CLAMP` for MatCap and 1D Ramp textures so boundary UVs never wrap.

`ue5/build_materials.py` enforces `virtual_texture_streaming == False` automatically when validating texture parameters (`require_no_virtual_textures: true`).

---

## 4. Zero-Permutation Material Instances (Zero Static Switches)

In UE 5.4, any `MaterialInstanceConstant` that overrides a `StaticSwitchParameter` compiles and embeds its **own** full inline `FMaterialShaderMap` when `bShareMaterialShaderCode=False`. Across 6–10 character Material Instances, that multiplies compile time and cooked `.uexp` size unnecessarily.

CrossShade-UE5 eliminates static switches completely:
- `M_CrossShade_Surface` and `M_CrossShade_Masked` switch cleanly among `TextureRamp`, `Multilayer Math` (1st/2nd/3rd shadow bands), `Wrapped`, `Skin`, `Flat`, `Realistic` PBR, and `Cloth` via dynamic scalar parameters (`ShadingMode`, `PBRMix`, `UseMRO`, `UsePreStepAO`, `RimStrength`, `AntiRimStrength`, `MatCapAdd`, `EmissionStrength`). On `M_CrossShade_Masked`, scalar `AlphaCutoff` (default `0.5`) controls both alpha-clipped cutout (`Bc.A < AlphaCutoff`) and two-sided opaque cloth (`AlphaCutoff = 0.0`) with zero static switches.
- `ue5/build_materials.py` asserts `len(get_static_switch_parameter_names(asset)) == 0` on every Master Material **and** every Material Instance.
- Each Material Instance cooks to **0.6–3.9 KB** with `0` embedded shaders (verified across opaque, masked cutout `3.6 KB`, two-sided masked `1.5 KB`, visor, and outline instances) and shares its parent Master's compiled SM5 shader map 100%.

---

## 5. Guaranteed Built-In `/Engine/` Default Textures

Every `TextureSampleParameter2D` node on a Master Material must reference a valid shipping `/Engine/` texture to avoid unwanted external package dependencies:

| Sampler Type | Default Texture Asset Path |
|---|---|
| `SAMPLERTYPE_COLOR` (Albedo / Ramp / Visor MatCap) | `/Engine/EngineResources/WhiteSquareTexture` |
| `SAMPLERTYPE_COLOR` (Emissive / Surface MatCap) | `/Engine/EngineResources/Black` |
| `SAMPLERTYPE_LINEAR_COLOR` (Packed MRO) | `/Engine/EngineMaterials/BaseFlattenLinearColor` (gated by `UseMRO=0.0` default) |
| `SAMPLERTYPE_NORMAL` (Tangent Normal) | `/Engine/EngineMaterials/DefaultNormal` |

---

## 6. Headless Cook & Verification Checklist

Run a headless Windows cook with unversioned serialization:

```bash
UnrealEditor-Cmd.exe path/to/MyProject.uproject \
  -run=cook -targetplatform=Windows -unversioned \
  -stdout -utf8output -CrashForUAT
```

Before packaging or deploying your cooked assets (for example, into an IoStore container), run the automated pure-Python SM5 cook auditor:

```bash
python tools/audit_cooked_sm5.py \
  --materials-dir path/to/Saved/Cooked/Windows/MyProject/Content/Characters/Hero/Materials \
  --cooked-root path/to/Saved/Cooked/Windows/MyProject
```

You can also pass `--cooked-root` alone to scan the full cooked tree, `--master-prefix` / `--mi-prefix` for custom naming, or `--json` for machine-readable CI output. The tool exits `0` on `PASS` and `1` on `FAIL`.

Specifically, verify all five checks (checks 2–4 are automated by `tools/audit_cooked_sm5.py`):

1. **Zero cook errors or warnings**: Confirm the cook log ends with `Success - 0 error(s), 0 warning(s)` and reports D3D12 max feature level `SM5`.
2. **SM5-only bytecode inside Master `.uexp`**: Every cooked `M_CrossShade_*.uexp` contains ASCII `PCD3D_SM5` and zero occurrences of `PCD3D_SM6`.
3. **No `ShaderArchive` dependency**: Zero `ShaderArchive-*.ushaderbytecode` files exist under the cooked root or staged content.
4. **Zero embedded shaders in MIs**: Cooked `MI_*.uexp` files are small (`0.6–3.9 KB`) and contain neither `PCD3D_SM5` nor `PCD3D_SM6`.
5. **Clean container round-trip**: When packing into UE 5.4 IoStore Zen containers (`.pak` / `.utoc` / `.ucas`), verify container integrity and test a legacy round-trip against your target runtime's `global.utoc` to confirm zero missing imports.
