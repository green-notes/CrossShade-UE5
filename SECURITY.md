# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **CrossShade-UE5** (for example, in the stdlib PNG parser in `tools/pack_mro.py`, the Unity `.mat` YAML parser in `tools/extract_unity_mat_preset.py`, or the Blender / Unreal Engine scripts), please report it privately rather than opening a public issue:

1. Use GitHub's **Private Vulnerability Reporting** ("Report a vulnerability") under the repository's **Security** tab.
2. Include a minimal, sanitized reproduction case (no proprietary shaders, paid avatars, game files, or credentials).

Reports in **English or Japanese (英語・日本語対応)** are welcome.

## Supported Versions

| Version | Supported |
|---|---|
| `1.x` (`main`) | Yes |

## Security Design Notes

- **Zero third-party runtime dependencies:** All CLI tools (`tools/*.py`) run on the Python 3.10+ standard library only (no `yaml.load`, `eval`, `exec`, `pickle`, `subprocess`, or network calls).
- **Bounded PNG decoding:** `tools/pack_mro.py` enforces CRC verification, dimension/pixel limits (`16,384` per side, `67,108,864` pixels max), and bounded `zlib` decompression to guard against malformed PNGs and decompression bombs.
- **Untrusted inputs:** As with any local asset pipeline, inspect third-party `.blend`, `.fbx`, `.mat`, and `.json` files before running them inside Blender or Unreal Engine Editor Python.
