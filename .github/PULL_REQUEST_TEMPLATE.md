## Summary

<!-- Describe what this pull request changes and why. -->

## Type of Change

- [ ] Bug fix
- [ ] New Unity/VRChat shader profile (`tools/extract_unity_mat_preset.py`)
- [ ] UE 5 (5.0–5.9) Legacy / Substrate material or HLSL enhancement (`ue5/`)
- [ ] Blender outline builder enhancement (`blender/`)
- [ ] CLI utility (`tools/pack_mro.py`, `tools/audit_cooked_sm5.py`)
- [ ] Documentation / examples / CI

## Checklist

- [ ] **Unit tests pass**: `python -m unittest discover -s tests -v` succeeds cleanly with zero third-party dependencies.
- [ ] **HLSL ↔ `FALLBACK_HLSL` sync**: Any changes to `ue5/hlsl/*.hlsl` are mirrored 1:1 in `FALLBACK_HLSL` inside `ue5/build_materials.py` (or no HLSL was modified).
- [ ] **Zero static switches, Substrate & `PCD3D_SM5` invariants**: No static switch parameters added across Legacy or Substrate (`MP_FRONT_MATERIAL`) paths; `virtual_texture_streaming = False` and built-in `/Engine/` default texture rules preserved; if Master Materials changed, verified on UE 5.7–5.9 Substrate / Legacy and audited UE 5.4 `PCD3D_SM5` inline cook with `python tools/audit_cooked_sm5.py`.
- [ ] **Clean-room & hygiene**: Contains only original code/docs/synthetic fixtures — zero proprietary shader source code, third-party avatars/models, game assets, AES keys, or local filesystem paths.
- [ ] **Docs updated**: Relevant sections of `README.md`, `docs/`, or `CHANGELOG.md` updated where applicable.
