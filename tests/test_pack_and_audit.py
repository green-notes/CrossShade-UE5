"""Unit tests for tools/pack_mro.py, tools/audit_cooked_sm5.py, and flip_green_channel support.

Zero third-party dependencies required (pure Python stdlib unittest).
Covers:
  - Pure-Python stdlib PNG codec across Grayscale, RGB, Grayscale+Alpha, RGBA and all 5 PNG
    scanline filters (None, Sub, Up, Average, Paeth), multi-IDAT chunks, tRNS, and corruption checks.
  - MRO channel packing (roughness vs inverted smoothness, channel selectors, scalar fallbacks,
    constant-size packing, mismatched-size errors, invalid arguments).
  - OpenGL (+Y) -> DirectX (-Y) normal map green-channel inversion (RGB & RGBA).
  - Cooked UE 5.4 SM5 inline shader audit (PASS, SM6 detected, missing SM5, MI shader leak,
    ShaderArchive detected, overlapping prefixes, JSON output).
  - `ue5/build_materials.py` optional `flip_green_channel` validation & `_import_textures` behavior.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import struct
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"Failed to create spec for {path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pack_mod = _load_module("pack_mro", "tools/pack_mro.py")
audit_mod = _load_module("audit_cooked_sm5", "tools/audit_cooked_sm5.py")
ue5_mod = _load_module("build_materials_flip_test", "ue5/build_materials.py")
blender_mod = _load_module("build_outline_pack_test", "blender/build_inverted_hull_outline.py")

try:
    from PIL import Image as PILImage  # type: ignore

    HAS_PIL = True
except ImportError:
    PILImage = None
    HAS_PIL = False


def _make_pattern_pixels(width: int, height: int, channels: int) -> bytes:
    """Deterministic non-trivial byte pattern exercising modulo-256 wrap and edge pixels."""
    buf = bytearray(width * height * channels)
    idx = 0
    for y in range(height):
        for x in range(width):
            vals = (
                (x * 37 + y * 73 + 11) & 0xFF,
                (x * 19 + y * 131 + 200) & 0xFF,
                ((x ^ y) * 29 + 7) & 0xFF,
                (255 - ((x * 13 + y * 41) & 0xFF)) & 0xFF,
            )
            for c in range(channels):
                buf[idx] = vals[c]
                idx += 1
    return bytes(buf)


def _read_png_ihdr(path: Path) -> Tuple[int, int, int, int, int, int, int]:
    data = path.read_bytes()
    assert data[:8] == pack_mod.PNG_SIGNATURE
    chunk_len, chunk_type = struct.unpack(">I4s", data[8:16])
    assert chunk_len == 13 and chunk_type == b"IHDR"
    return struct.unpack(">IIBBBBB", data[16:29])


def _list_png_chunks(path: Path) -> List[bytes]:
    data = path.read_bytes()
    pos = 8
    names: List[bytes] = []
    while pos < len(data):
        clen, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        names.append(ctype)
        pos += 12 + clen
    return names


def _build_raw_png(
    ihdr_payload: bytes,
    idat_payloads: List[bytes],
    extra_chunks: List[Tuple[bytes, bytes]] | None = None,
) -> bytes:
    parts = [pack_mod.PNG_SIGNATURE, pack_mod._pack_png_chunk(b"IHDR", ihdr_payload)]
    if extra_chunks:
        for ctype, cdata in extra_chunks:
            parts.append(pack_mod._pack_png_chunk(ctype, cdata))
    for idat in idat_payloads:
        parts.append(pack_mod._pack_png_chunk(b"IDAT", idat))
    parts.append(pack_mod._pack_png_chunk(b"IEND", b""))
    return b"".join(parts)


class TestStdlibPNGCodec(unittest.TestCase):
    def test_roundtrip_all_color_types_and_all_five_filters(self) -> None:
        width, height = 13, 9
        color_specs = [
            (pack_mod.COLOR_TYPE_GRAY, 1),
            (pack_mod.COLOR_TYPE_RGB, 3),
            (pack_mod.COLOR_TYPE_GRAY_ALPHA, 2),
            (pack_mod.COLOR_TYPE_RGBA, 4),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for color_type, channels in color_specs:
                raw_pixels = _make_pattern_pixels(width, height, channels)
                for filter_type in (0, 1, 2, 3, 4):
                    png_path = root / f"ct{color_type}_f{filter_type}.png"
                    pack_mod.write_png_stdlib(
                        png_path,
                        width,
                        height,
                        raw_pixels,
                        color_type=color_type,
                        filter_type=filter_type,
                    )
                    decoded = pack_mod.read_png_stdlib(png_path)
                    self.assertEqual(decoded.width, width)
                    self.assertEqual(decoded.height, height)
                    self.assertEqual(decoded.source_channels, channels)
                    self.assertEqual(decoded.backend, "stdlib")

                    # Verify exact per-pixel RGBA expansion
                    for i in range(width * height):
                        r, g, b, a = decoded.rgba[i * 4 : i * 4 + 4]
                        if channels == 1:
                            v = raw_pixels[i]
                            self.assertEqual((r, g, b, a), (v, v, v, 255))
                        elif channels == 2:
                            v, av = raw_pixels[i * 2 : i * 2 + 2]
                            self.assertEqual((r, g, b, a), (v, v, v, av))
                        elif channels == 3:
                            er, eg, eb = raw_pixels[i * 3 : i * 3 + 3]
                            self.assertEqual((r, g, b, a), (er, eg, eb, 255))
                        else:
                            er, eg, eb, ea = raw_pixels[i * 4 : i * 4 + 4]
                            self.assertEqual((r, g, b, a), (er, eg, eb, ea))

    def test_multi_idat_chunks_and_trns_transparency(self) -> None:
        width, height = 4, 2
        # RGB pixels where pixel (1, 0) matches transparent key (10, 20, 30)
        pixels = bytes(
            [
                1, 2, 3, 10, 20, 30, 40, 50, 60, 70, 80, 90,
                10, 20, 30, 100, 110, 120, 130, 140, 150, 255, 0, 128,
            ]
        )
        filtered = pack_mod._filter_scanlines(pixels, width, height, 3, filter_type=4)
        compressed = zlib.compress(filtered)
        # Split compressed stream across 3 separate IDAT chunks
        split1 = len(compressed) // 3
        split2 = (2 * len(compressed)) // 3
        ihdr = struct.pack(">IIBBBBB", width, height, 8, pack_mod.COLOR_TYPE_RGB, 0, 0, 0)
        trns = struct.pack(">HHH", 10, 20, 30)
        raw_png = _build_raw_png(
            ihdr,
            [compressed[:split1], compressed[split1:split2], compressed[split2:]],
            extra_chunks=[(b"tRNS", trns)],
        )

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "multi_idat_trns.png"
            p.write_bytes(raw_png)
            img = pack_mod.read_png_stdlib(p)
            self.assertEqual((img.width, img.height), (width, height))
            self.assertTrue(img.has_alpha)
            # Pixel 0 opaque, pixel 1 transparent, pixel 4 transparent
            self.assertEqual(tuple(img.rgba[0:4]), (1, 2, 3, 255))
            self.assertEqual(tuple(img.rgba[4:8]), (10, 20, 30, 0))
            self.assertEqual(tuple(img.rgba[16:20]), (10, 20, 30, 0))
            self.assertEqual(tuple(img.rgba[28:32]), (255, 0, 128, 255))

    def test_corrupt_crc_and_unsupported_png_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Corrupt CRC
            good = root / "good.png"
            pack_mod.write_png_stdlib(good, 2, 2, bytes([128] * 12), color_type=pack_mod.COLOR_TYPE_RGB)
            bad_bytes = bytearray(good.read_bytes())
            bad_bytes[-1] ^= 0xFF  # corrupt IEND CRC
            bad_crc = root / "bad_crc.png"
            bad_crc.write_bytes(bytes(bad_bytes))
            with self.assertRaises(pack_mod.PNGError):
                pack_mod.read_png_stdlib(bad_crc)

            # Unsupported 16-bit PNG raises UnsupportedPNGError in stdlib-only mode
            ihdr_16 = struct.pack(">IIBBBBB", 2, 2, 16, pack_mod.COLOR_TYPE_GRAY, 0, 0, 0)
            p16 = root / "gray16.png"
            p16.write_bytes(_build_raw_png(ihdr_16, [zlib.compress(b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00")]))
            with self.assertRaises(pack_mod.UnsupportedPNGError):
                pack_mod.read_image(p16, stdlib_only=True)

            # Unsupported interlaced PNG raises UnsupportedPNGError
            ihdr_interlaced = struct.pack(">IIBBBBB", 2, 2, 8, pack_mod.COLOR_TYPE_RGB, 0, 0, 1)
            p_int = root / "interlaced.png"
            p_int.write_bytes(_build_raw_png(ihdr_interlaced, [zlib.compress(b"\x00")]))
            with self.assertRaises(pack_mod.UnsupportedPNGError):
                pack_mod.read_image(p_int, stdlib_only=True)

            # Unsupported palette PNG raises UnsupportedPNGError
            ihdr_pal = struct.pack(">IIBBBBB", 2, 2, 8, pack_mod.COLOR_TYPE_PALETTE, 0, 0, 0)
            p_pal = root / "palette.png"
            p_pal.write_bytes(_build_raw_png(ihdr_pal, [zlib.compress(b"\x00\x00\x00\x00\x00\x00")]))
            with self.assertRaises(pack_mod.UnsupportedPNGError):
                pack_mod.read_image(p_pal, stdlib_only=True)

            # When Pillow is unavailable and stdlib_only=False, raise helpful UnsupportedPNGError
            orig_pil_reader = pack_mod._read_image_pillow

            def _missing_pil(_p: Path) -> Any:
                raise ImportError("No module named 'PIL'")

            pack_mod._read_image_pillow = _missing_pil
            try:
                with self.assertRaises(pack_mod.UnsupportedPNGError) as ctx:
                    pack_mod.read_image(p_pal, stdlib_only=False)
                self.assertIn("Pillow", str(ctx.exception))
            finally:
                pack_mod._read_image_pillow = orig_pil_reader

    @unittest.skipUnless(HAS_PIL, "Pillow not installed in this environment")
    def test_optional_pillow_interop_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Stdlib writer output across all 5 filters decodes cleanly in Pillow
            raw = _make_pattern_pixels(7, 5, 3)
            for ftype in (0, 1, 2, 3, 4):
                p = root / f"stdlib_f{ftype}.png"
                pack_mod.write_png_stdlib(p, 7, 5, raw, color_type=pack_mod.COLOR_TYPE_RGB, filter_type=ftype)
                with PILImage.open(p) as im:
                    self.assertEqual(im.size, (7, 5))
                    self.assertEqual(im.mode, "RGB")
                    self.assertEqual(im.tobytes(), raw)

            # Palette PNG triggers Pillow fallback when stdlib_only=False
            pal_path = root / "pil_palette.png"
            im_rgb = PILImage.frombytes("RGB", (4, 4), _make_pattern_pixels(4, 4, 3))
            im_p = im_rgb.convert("P", palette=PILImage.ADAPTIVE, colors=8)
            im_p.save(pal_path)
            with self.assertRaises(pack_mod.UnsupportedPNGError):
                pack_mod.read_image(pal_path, stdlib_only=True)
            img = pack_mod.read_image(pal_path, stdlib_only=False)
            self.assertEqual(img.backend, "pillow")
            self.assertEqual((img.width, img.height), (4, 4))


class TestMROPackerAndNormalFlip(unittest.TestCase):
    def test_pack_mro_with_roughness_and_inverted_smoothness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            w, h = 2, 2
            # Metallic (Grayscale): [0, 64, 192, 255]
            m_path = root / "metal.png"
            pack_mod.write_png_stdlib(
                m_path, w, h, bytes([0, 64, 192, 255]), color_type=pack_mod.COLOR_TYPE_GRAY, filter_type=1
            )
            # Roughness (RGB, stored in R): [10, 80, 160, 240]
            r_path = root / "rough.png"
            pack_mod.write_png_stdlib(
                r_path,
                w,
                h,
                bytes([10, 0, 0, 80, 0, 0, 160, 0, 0, 240, 0, 0]),
                color_type=pack_mod.COLOR_TYPE_RGB,
                filter_type=4,
            )
            # Smoothness (Grayscale): [0, 128, 191, 255] -> inverted Roughness [255, 127, 64, 0]
            s_path = root / "smooth.png"
            pack_mod.write_png_stdlib(
                s_path, w, h, bytes([0, 128, 191, 255]), color_type=pack_mod.COLOR_TYPE_GRAY, filter_type=2
            )
            # AO (RGBA, stored in G channel): [255, 200, 100, 50]
            ao_path = root / "ao.png"
            pack_mod.write_png_stdlib(
                ao_path,
                w,
                h,
                bytes([0, 255, 0, 255, 0, 200, 0, 255, 0, 100, 0, 255, 0, 50, 0, 255]),
                color_type=pack_mod.COLOR_TYPE_RGBA,
                filter_type=3,
            )

            # Case 1: Metallic + Roughness + AO (via --ao-channel g)
            out_rough = root / "T_Rough_MRO.png"
            buf1 = io.StringIO()
            with contextlib.redirect_stdout(buf1):
                rc = pack_mod.main(
                    [
                        "--metallic", str(m_path),
                        "--roughness", str(r_path),
                        "--ao", str(ao_path),
                        "--ao-channel", "g",
                        "--output", str(out_rough),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertIn("Packed MRO", buf1.getvalue())
            ihdr = _read_png_ihdr(out_rough)
            self.assertEqual(ihdr[:4], (w, h, 8, pack_mod.COLOR_TYPE_RGB))
            # Linear data PNG must not carry sRGB or gAMA chunks
            chunks = _list_png_chunks(out_rough)
            self.assertNotIn(b"sRGB", chunks)
            self.assertNotIn(b"gAMA", chunks)

            dec = pack_mod.read_png_stdlib(out_rough)
            expected_rough = [
                (0, 10, 255, 255),
                (64, 80, 200, 255),
                (192, 160, 100, 255),
                (255, 240, 50, 255),
            ]
            for i, exp in enumerate(expected_rough):
                self.assertEqual(tuple(dec.rgba[i * 4 : i * 4 + 4]), exp)

            # Case 2: Metallic + Smoothness (inverted) + AO
            out_smooth = root / "T_Smooth_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc2 = pack_mod.main(
                    [
                        "--metallic", str(m_path),
                        "--smoothness", str(s_path),
                        "--ao", str(ao_path),
                        "--ao-channel", "g",
                        "--output", str(out_smooth),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc2, 0)
            dec2 = pack_mod.read_png_stdlib(out_smooth)
            expected_smooth = [
                (0, 255, 255, 255),
                (64, 127, 200, 255),
                (192, 64, 100, 255),
                (255, 0, 50, 255),
            ]
            for i, exp in enumerate(expected_smooth):
                self.assertEqual(tuple(dec2.rgba[i * 4 : i * 4 + 4]), exp)

    def test_unity_metallic_gloss_rgba_and_scalar_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Unity Standard _MetallicGlossMap: R=Metallic, A=Smoothness
            mg_path = root / "MetallicGloss.png"
            pack_mod.write_png_stdlib(
                mg_path,
                2,
                1,
                bytes([255, 0, 0, 204, 0, 0, 0, 51]),  # M=[255,0], Smooth=[204,51] -> Rough=[51,204]
                color_type=pack_mod.COLOR_TYPE_RGBA,
            )

            out_mg = root / "T_MG_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = pack_mod.main(
                    [
                        "--metallic", str(mg_path),
                        "--metallic-channel", "r",
                        "--smoothness", str(mg_path),
                        "--smoothness-channel", "a",
                        "--ao-default", "0.8",
                        "--output", str(out_mg),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc, 0)
            dec = pack_mod.read_png_stdlib(out_mg)
            ao_u8 = int(round(0.8 * 255))
            self.assertEqual(tuple(dec.rgba[0:4]), (255, 51, ao_u8, 255))
            self.assertEqual(tuple(dec.rgba[4:8]), (0, 204, ao_u8, 255))

            # Scalar fallbacks with only --ao supplied + luminance channel check
            ao_path = root / "ao_only.png"
            pack_mod.write_png_stdlib(
                ao_path, 2, 1, bytes([100, 200, 50, 255, 255, 255]), color_type=pack_mod.COLOR_TYPE_RGB
            )
            out_fb = root / "T_Fallback_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_fb = pack_mod.main(
                    [
                        "--ao", str(ao_path),
                        "--ao-channel", "l",
                        "--metallic-default", "0.25",
                        "--roughness-default", "0.5",
                        "--output", str(out_fb),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc_fb, 0)
            dec_fb = pack_mod.read_png_stdlib(out_fb)
            expected_lum0 = int(round(0.2126 * 100 + 0.7152 * 200 + 0.0722 * 50))
            self.assertEqual(tuple(dec_fb.rgba[0:4]), (64, 128, expected_lum0, 255))
            self.assertEqual(tuple(dec_fb.rgba[4:8]), (64, 128, 255, 255))

            # Constant MRO map via --size
            out_const = root / "T_Const_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_c = pack_mod.main(
                    [
                        "--size", "3x2",
                        "--metallic-default", "0.0",
                        "--roughness-default", "1.0",
                        "--ao-default", "0.5",
                        "--output", str(out_const),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc_c, 0)
            dec_c = pack_mod.read_png_stdlib(out_const)
            self.assertEqual((dec_c.width, dec_c.height), (3, 2))
            for i in range(6):
                self.assertEqual(tuple(dec_c.rgba[i * 4 : i * 4 + 4]), (0, 255, 128, 255))

    def test_mismatched_sizes_and_invalid_inputs_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a_path = root / "a_4x4.png"
            b_path = root / "b_8x4.png"
            pack_mod.write_png_stdlib(a_path, 4, 4, bytes([100] * 16), color_type=pack_mod.COLOR_TYPE_GRAY)
            pack_mod.write_png_stdlib(b_path, 8, 4, bytes([200] * 32), color_type=pack_mod.COLOR_TYPE_GRAY)
            out_path = root / "mismatch.png"

            with self.assertRaises(ValueError) as ctx:
                pack_mod.pack_mro(output=out_path, metallic=a_path, roughness=b_path, stdlib_only=True)
            self.assertIn("Mismatched", str(ctx.exception))

            # CLI returns non-zero on mismatch
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = pack_mod.main(
                    ["--metallic", str(a_path), "--roughness", str(b_path), "--output", str(out_path)]
                )
            self.assertNotEqual(rc, 0)
            self.assertFalse(out_path.exists())

            # Out-of-range default fails
            with self.assertRaises(ValueError):
                pack_mod.pack_mro(output=out_path, size=(2, 2), metallic_default=1.5)

            # Both roughness and smoothness rejected
            with self.assertRaises(ValueError):
                pack_mod.pack_mro(output=out_path, roughness=a_path, smoothness=a_path)

    def test_flip_normal_y_rgb_rgba_and_combined_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # OpenGL (+Y) RGB normal map: flat (128,128,255), +Y (128,255,128), -Y (128,0,128)
            gl_rgb = root / "N_GL_RGB.png"
            pack_mod.write_png_stdlib(
                gl_rgb,
                3,
                1,
                bytes([128, 128, 255, 128, 255, 128, 128, 0, 128]),
                color_type=pack_mod.COLOR_TYPE_RGB,
                filter_type=4,
            )
            dx_rgb = root / "N_DX_RGB.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = pack_mod.main(
                    [
                        "--flip-normal-y", str(gl_rgb),
                        "--normal-output", str(dx_rgb),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(_read_png_ihdr(dx_rgb)[3], pack_mod.COLOR_TYPE_RGB)
            dec = pack_mod.read_png_stdlib(dx_rgb)
            self.assertEqual(tuple(dec.rgba[0:4]), (128, 127, 255, 255))
            self.assertEqual(tuple(dec.rgba[4:8]), (128, 0, 128, 255))
            self.assertEqual(tuple(dec.rgba[8:12]), (128, 255, 128, 255))

            # OpenGL (+Y) RGBA normal map preserves alpha channel
            gl_rgba = root / "N_GL_RGBA.png"
            pack_mod.write_png_stdlib(
                gl_rgba,
                2,
                1,
                bytes([120, 200, 250, 42, 130, 50, 240, 199]),
                color_type=pack_mod.COLOR_TYPE_RGBA,
            )
            dx_rgba = root / "N_DX_RGBA.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_a = pack_mod.main(
                    [
                        "--flip-normal-y", str(gl_rgba),
                        "--normal-output", str(dx_rgba),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc_a, 0)
            self.assertEqual(_read_png_ihdr(dx_rgba)[3], pack_mod.COLOR_TYPE_RGBA)
            dec_a = pack_mod.read_png_stdlib(dx_rgba)
            self.assertEqual(tuple(dec_a.rgba[0:4]), (120, 55, 250, 42))
            self.assertEqual(tuple(dec_a.rgba[4:8]), (130, 205, 240, 199))

            # Combined MRO + normal flip in a single CLI invocation
            mro_out = root / "T_Combo_MRO.png"
            norm_out = root / "T_Combo_N.png"
            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                rc_combo = pack_mod.main(
                    [
                        "--size", "2x2",
                        "--output", str(mro_out),
                        "--flip-normal-y", str(gl_rgb),
                        "--normal-output", str(norm_out),
                        "--json",
                    ]
                )
            self.assertEqual(rc_combo, 0)
            payload = json.loads(out_buf.getvalue())
            self.assertIn("mro", payload)
            self.assertIn("normal_flip", payload)
            self.assertTrue(mro_out.is_file() and norm_out.is_file())

            # Grayscale image rejected for normal map flip
            gray_path = root / "gray.png"
            pack_mod.write_png_stdlib(gray_path, 2, 2, bytes([128] * 4), color_type=pack_mod.COLOR_TYPE_GRAY)
            with self.assertRaises(ValueError):
                pack_mod.flip_normal_green(gray_path, root / "bad_norm.png", stdlib_only=True)

    def test_vrchat_channel_swap_recipes_stdlib_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Unity/lilToon _MetallicGlossMap (same RGBA PNG: R=Metal, A=Smooth -> 1-A Rough)
            #    + _OcclusionMap (RGB PNG: G=AO), verified pixel-for-pixel in --stdlib-only mode
            mg_path = root / "MetallicGlossMap.png"
            pack_mod.write_png_stdlib(
                mg_path,
                2,
                2,
                bytes(
                    [
                        255, 11, 22, 200,  # M=255, Smooth=200 -> Rough=55
                        128, 33, 44, 255,  # M=128, Smooth=255 -> Rough=0
                        0, 55, 66, 0,      # M=0,   Smooth=0   -> Rough=255
                        64, 77, 88, 100,   # M=64,  Smooth=100 -> Rough=155
                    ]
                ),
                color_type=pack_mod.COLOR_TYPE_RGBA,
                filter_type=4,
            )
            occ_path = root / "OcclusionMap.png"
            pack_mod.write_png_stdlib(
                occ_path,
                2,
                2,
                bytes([10, 250, 20, 30, 180, 40, 50, 90, 60, 70, 15, 80]),
                color_type=pack_mod.COLOR_TYPE_RGB,
                filter_type=3,
            )
            out_mg = root / "T_UnityLilToon_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc1 = pack_mod.main(
                    [
                        "--metallic", str(mg_path),
                        "--metallic-channel", "r",
                        "--smoothness", str(mg_path),
                        "--smoothness-channel", "a",
                        "--ao", str(occ_path),
                        "--ao-channel", "g",
                        "--output", str(out_mg),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc1, 0)
            self.assertEqual(_read_png_ihdr(out_mg)[:4], (2, 2, 8, pack_mod.COLOR_TYPE_RGB))
            dec1 = pack_mod.read_png_stdlib(out_mg)
            expected1 = [
                (255, 55, 250, 255),
                (128, 0, 180, 255),
                (0, 255, 90, 255),
                (64, 155, 15, 255),
            ]
            for i, exp in enumerate(expected1):
                self.assertEqual(tuple(dec1.rgba[i * 4 : i * 4 + 4]), exp)

            # 2. Mochie Standard _PackedMap (same RGB PNG: R=AO, G=Roughness, B=Metallic -> swap R<->B)
            mochie_path = root / "Mochie_PackedMap.png"
            pack_mod.write_png_stdlib(
                mochie_path,
                2,
                2,
                bytes(
                    [
                        240, 60, 10,   # AO=240, Rgh=60,  Met=10  -> MRO=(10, 60, 240)
                        200, 128, 255, # AO=200, Rgh=128, Met=255 -> MRO=(255, 128, 200)
                        80, 255, 0,    # AO=80,  Rgh=255, Met=0   -> MRO=(0, 255, 80)
                        15, 0, 192,    # AO=15,  Rgh=0,   Met=192 -> MRO=(192, 0, 15)
                    ]
                ),
                color_type=pack_mod.COLOR_TYPE_RGB,
                filter_type=4,
            )
            out_mochie = root / "T_Mochie_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc2 = pack_mod.main(
                    [
                        "--metallic", str(mochie_path),
                        "--metallic-channel", "b",
                        "--roughness", str(mochie_path),
                        "--roughness-channel", "g",
                        "--ao", str(mochie_path),
                        "--ao-channel", "r",
                        "--output", str(out_mochie),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc2, 0)
            self.assertEqual(_read_png_ihdr(out_mochie)[:4], (2, 2, 8, pack_mod.COLOR_TYPE_RGB))
            dec2 = pack_mod.read_png_stdlib(out_mochie)
            expected2 = [
                (10, 60, 240, 255),
                (255, 128, 200, 255),
                (0, 255, 80, 255),
                (192, 0, 15, 255),
            ]
            for i, exp in enumerate(expected2):
                self.assertEqual(tuple(dec2.rgba[i * 4 : i * 4 + 4]), exp)

            # 3. Poiyomi _ShadowBorderMask AO-only with scalar Metallic/Roughness fallbacks
            poi_ao_path = root / "ShadowBorderMask.png"
            pack_mod.write_png_stdlib(
                poi_ao_path,
                3,
                1,
                bytes([255, 128, 32]),
                color_type=pack_mod.COLOR_TYPE_GRAY,
                filter_type=1,
            )
            out_poi = root / "T_Poiyomi_AO_MRO.png"
            with contextlib.redirect_stdout(io.StringIO()):
                rc3 = pack_mod.main(
                    [
                        "--metallic-default", "0.0",
                        "--roughness-default", "0.6",
                        "--ao", str(poi_ao_path),
                        "--ao-channel", "r",
                        "--output", str(out_poi),
                        "--stdlib-only",
                    ]
                )
            self.assertEqual(rc3, 0)
            dec3 = pack_mod.read_png_stdlib(out_poi)
            rough_u8 = int(round(0.6 * 255))
            self.assertEqual(tuple(dec3.rgba[0:4]), (0, rough_u8, 255, 255))
            self.assertEqual(tuple(dec3.rgba[4:8]), (0, rough_u8, 128, 255))
            self.assertEqual(tuple(dec3.rgba[8:12]), (0, rough_u8, 32, 255))


class TestCookedSM5Audit(unittest.TestCase):
    @staticmethod
    def _create_clean_cooked_tree(root: Path) -> Path:
        mats = root / "Content" / "Hero" / "Materials"
        mats.mkdir(parents=True)
        for mname in ("M_CrossShade_Surface.uexp", "M_CrossShade_Visor.uexp", "M_CrossShade_Outline.uexp"):
            (mats / mname).write_bytes(b"\x00\x01header_PCD3D_SM5_inline_bytecode\x00" * 16)
        for iname in ("MI_Hero_Body.uexp", "MI_Hero_Visor.uexp", "MI_Hero_Outline.uexp"):
            (mats / iname).write_bytes(b"\x00\x02material_instance_params_only\x00" * 8)
        # Non-material texture .uexp should be ignored
        (mats / "T_Hero_Bc.uexp").write_bytes(b"\x00texture_bulk\x00")
        return mats

    def test_clean_sm5_cooked_dir_passes_table_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mats = self._create_clean_cooked_tree(root)

            # Text summary table mode
            out_txt = io.StringIO()
            with contextlib.redirect_stdout(out_txt):
                rc = audit_mod.main(["--materials-dir", str(mats), "--cooked-root", str(root)])
            self.assertEqual(rc, 0)
            text = out_txt.getvalue()
            self.assertIn("PASS", text)
            self.assertIn("M_CrossShade_Surface.uexp", text)
            self.assertIn("ShaderArchives under cooked root: 0 (PASS)", text)

            # JSON mode + cooked-root-only invocation
            out_json = io.StringIO()
            with contextlib.redirect_stdout(out_json):
                rc_j = audit_mod.main(["--cooked-root", str(root), "--json"])
            self.assertEqual(rc_j, 0)
            rep = json.loads(out_json.getvalue())
            self.assertTrue(rep["passed"])
            self.assertEqual(rep["status"], "PASS")
            self.assertEqual(rep["summary"]["master_count"], 3)
            self.assertEqual(rep["summary"]["instance_count"], 3)
            self.assertEqual(rep["summary"]["shader_archive_count"], 0)
            self.assertEqual(rep["ignored_uexp_count"], 1)

    def test_sm6_in_master_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mats = self._create_clean_cooked_tree(root)
            (mats / "M_CrossShade_Surface.uexp").write_bytes(b"PCD3D_SM5_and_PCD3D_SM6_bytecode")

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = audit_mod.main(["--materials-dir", str(mats), "--cooked-root", str(root), "--json"])
            self.assertEqual(rc, 1)
            rep = json.loads(out.getvalue())
            self.assertFalse(rep["passed"])
            self.assertTrue(any("PCD3D_SM6" in msg for msg in rep["failures"]))

    def test_missing_sm5_in_master_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mats = self._create_clean_cooked_tree(root)
            (mats / "M_CrossShade_Outline.uexp").write_bytes(b"stripped_master_no_inline_shaders")

            rep = audit_mod.audit_cooked_directory(materials_dir=mats, cooked_root=root)
            self.assertFalse(rep["passed"])
            self.assertTrue(any("missing inline PCD3D_SM5" in msg for msg in rep["failures"]))

    def test_mi_shader_leak_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mats = self._create_clean_cooked_tree(root)
            (mats / "MI_Hero_Body.uexp").write_bytes(b"static_switch_leak_PCD3D_SM5_shader_map")

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = audit_mod.main(["--materials-dir", str(mats), "--json"])
            self.assertEqual(rc, 1)
            rep = json.loads(out.getvalue())
            self.assertFalse(rep["passed"])
            self.assertTrue(any("MI_Hero_Body.uexp" in msg and "embeds shader" in msg for msg in rep["failures"]))

    def test_shader_archive_detected_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mats = self._create_clean_cooked_tree(root)
            arch_dir = root / "Content"
            (arch_dir / "ShaderArchive-DemoProject-PCD3D_SM5.ushaderbytecode").write_bytes(b"archive")

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = audit_mod.main(["--materials-dir", str(mats), "--cooked-root", str(root), "--json"])
            self.assertEqual(rc, 1)
            rep = json.loads(out.getvalue())
            self.assertFalse(rep["passed"])
            self.assertEqual(rep["summary"]["shader_archive_count"], 1)
            self.assertTrue(any("ShaderArchive" in msg for msg in rep["failures"]))

    def test_overlapping_custom_prefixes_and_empty_dir_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom_dir = root / "Custom"
            custom_dir.mkdir()
            (custom_dir / "Mat_Surface.uexp").write_bytes(b"PCD3D_SM5")
            (custom_dir / "MatInst_Body.uexp").write_bytes(b"params_only")

            rep = audit_mod.audit_cooked_directory(
                materials_dir=custom_dir,
                master_prefix="Mat_",
                mi_prefix="MatInst_",
            )
            self.assertTrue(rep["passed"])
            self.assertEqual(rep["summary"]["master_count"], 1)
            self.assertEqual(rep["summary"]["instance_count"], 1)

            # Overlapping prefix without underscore ("Mat" vs "MatInst") still resolves longest first
            rep2 = audit_mod.audit_cooked_directory(
                materials_dir=custom_dir,
                master_prefix="Mat",
                mi_prefix="MatInst",
            )
            self.assertTrue(rep2["passed"])
            self.assertEqual(rep2["summary"]["master_count"], 1)
            self.assertEqual(rep2["summary"]["instance_count"], 1)

            # Empty directory fails
            empty_dir = root / "Empty"
            empty_dir.mkdir()
            rep_empty = audit_mod.audit_cooked_directory(materials_dir=empty_dir)
            self.assertFalse(rep_empty["passed"])
            self.assertTrue(any("No cooked material .uexp" in msg for msg in rep_empty["failures"]))

            # Non-existent directory fails cleanly with exit code 1
            missing = root / "DoesNotExist"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_miss = audit_mod.main(["--materials-dir", str(missing)])
            self.assertEqual(rc_miss, 1)


class TestBuildMaterialsFlipGreenChannel(unittest.TestCase):
    def test_validate_preset_flip_green_channel(self) -> None:
        base_cfg: Dict[str, Any] = {
            "material_dir": "/Game/Hero/Materials",
            "texture_dir": "/Game/Hero/Textures",
            "textures_to_import": [
                {
                    "source": "Armor_N.png",
                    "asset_name": "T_Armor_N",
                    "compression": "TC_NORMALMAP",
                    "srgb": False,
                    "flip_green_channel": True,
                }
            ],
            "materials": {
                "MI_Armor": {"master": "surface", "scalars": {"ShadingMode": 1.0}},
            },
        }
        self.assertEqual(ue5_mod.validate_preset(base_cfg), [])

        bad_cfg = json.loads(json.dumps(base_cfg))
        bad_cfg["textures_to_import"][0]["flip_green_channel"] = "yes"
        errs = ue5_mod.validate_preset(bad_cfg)
        self.assertTrue(any("flip_green_channel" in e for e in errs))

    def test_import_textures_sets_and_reports_flip_green_channel(self) -> None:
        class _FakeTexture:
            def __init__(self) -> None:
                self.props: Dict[str, Any] = {
                    "srgb": True,
                    "virtual_texture_streaming": False,
                    "flip_green_channel": False,
                }
                self.set_calls: List[Tuple[str, Any]] = []

            def modify(self) -> None:
                pass

            def set_editor_property(self, key: str, value: Any) -> None:
                self.set_calls.append((key, value))
                self.props[key] = value

            def get_editor_property(self, key: str) -> Any:
                return self.props[key]

        class _FakeAssetImportTask:
            def __init__(self) -> None:
                self.filename = ""
                self.destination_path = ""
                self.destination_name = ""
                self.replace_existing = False
                self.replace_existing_settings = False
                self.automated = False
                self.save = False

        fake_unreal = types.SimpleNamespace(
            AssetImportTask=_FakeAssetImportTask,
            TextureCompressionSettings=types.SimpleNamespace(
                TC_DEFAULT="TC_DEFAULT",
                TC_NORMALMAP="TC_NORMALMAP",
            ),
            TextureGroup=types.SimpleNamespace(
                TEXTUREGROUP_CHARACTER="TEXTUREGROUP_CHARACTER",
            ),
            TextureAddress=types.SimpleNamespace(TA_CLAMP="TA_CLAMP"),
        )

        textures_by_path: Dict[str, _FakeTexture] = {}

        class _FakeAT:
            def import_asset_tasks(self, tasks: List[Any]) -> None:
                for t in tasks:
                    textures_by_path[f"{t.destination_path}/{t.destination_name}"] = _FakeTexture()

        class _FakeEAL:
            def load_asset(self, path: str) -> Any:
                return textures_by_path.get(path)

            def save_loaded_asset(self, asset: Any, only_if_is_dirty: bool = False) -> bool:
                return True

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            norm_src = root / "normal.png"
            bc_src = root / "bc.png"
            norm_src.write_bytes(b"png")
            bc_src.write_bytes(b"png")

            orig_unreal = ue5_mod.unreal
            ue5_mod.unreal = fake_unreal
            try:
                imported = ue5_mod._import_textures(
                    _FakeAT(),
                    _FakeEAL(),
                    "/Game/Hero/Textures",
                    [
                        {
                            "source": str(norm_src),
                            "asset_name": "T_Hero_N",
                            "compression": "TC_NORMALMAP",
                            "srgb": False,
                            "flip_green_channel": True,
                        },
                        {
                            "source": str(bc_src),
                            "asset_name": "T_Hero_Bc",
                            "compression": "TC_DEFAULT",
                            "srgb": True,
                        },
                    ],
                )
            finally:
                ue5_mod.unreal = orig_unreal

            self.assertTrue(imported["T_Hero_N"]["flip_green_channel"])
            self.assertFalse(imported["T_Hero_Bc"]["flip_green_channel"])
            # Verify flip_green_channel was explicitly set ONLY for T_Hero_N
            n_set_keys = [k for k, _ in textures_by_path["/Game/Hero/Textures/T_Hero_N"].set_calls]
            bc_set_keys = [k for k, _ in textures_by_path["/Game/Hero/Textures/T_Hero_Bc"].set_calls]
            self.assertIn("flip_green_channel", n_set_keys)
            self.assertNotIn("flip_green_channel", bc_set_keys)


class TestMaskedMasterSchemaAndPreset(unittest.TestCase):
    def test_masked_schema_and_alpha_cutoff_validation(self) -> None:
        self.assertIn("masked", ue5_mod.MASTER_PARAMETER_SCHEMA)
        self.assertEqual(ue5_mod.DEFAULT_MASTER_NAMES["masked"], "M_CrossShade_Masked")

        surf_schema = ue5_mod.MASTER_PARAMETER_SCHEMA["surface"]
        mask_schema = ue5_mod.MASTER_PARAMETER_SCHEMA["masked"]
        self.assertEqual(mask_schema["textures"], surf_schema["textures"])
        self.assertEqual(mask_schema["vectors"], surf_schema["vectors"])
        self.assertEqual(mask_schema["scalars"], surf_schema["scalars"] | {"AlphaCutoff"})
        self.assertNotIn("AlphaCutoff", surf_schema["scalars"])

        # Valid masked preset with cutout and two-sided opaque (AlphaCutoff=0.0)
        cfg = {
            "material_dir": "/Game/Hero/Materials",
            "texture_dir": "/Game/Hero/Textures",
            "masters": {
                "surface": "M_CrossShade_Surface",
                "masked": "M_CrossShade_Masked",
                "outline": "M_CrossShade_Outline",
                "visor": "M_CrossShade_Visor",
            },
            "materials": {
                "MI_Lashes": {
                    "master": "masked",
                    "textures": {"Bc": "T_Lashes_Bc"},
                    "scalars": {"ShadingMode": 1.0, "AlphaCutoff": 0.45},
                },
                "MI_Cape": {
                    "master": "masked",
                    "textures": {"Bc": "T_Cape_Bc"},
                    "scalars": {"ShadingMode": 5.0, "AlphaCutoff": 0.0},
                },
            },
        }
        self.assertEqual(ue5_mod.validate_preset(cfg), [])

        # AlphaCutoff is rejected on opaque surface master and when non-numeric/bool
        bad_surface = json.loads(json.dumps(cfg))
        bad_surface["materials"]["MI_BadSurf"] = {
            "master": "surface",
            "scalars": {"AlphaCutoff": 0.5},
        }
        errs = ue5_mod.validate_preset(bad_surface)
        self.assertTrue(any("AlphaCutoff" in e and "surface" in e for e in errs))

        bad_type = json.loads(json.dumps(cfg))
        bad_type["materials"]["MI_Lashes"]["scalars"]["AlphaCutoff"] = True
        errs2 = ue5_mod.validate_preset(bad_type)
        self.assertTrue(any("AlphaCutoff" in e and "numeric" in e for e in errs2))

    def test_backward_compat_when_masters_masked_omitted(self) -> None:
        legacy_cfg = {
            "material_dir": "/Game/Legacy/Materials",
            "masters": {
                "surface": "M_Custom_Surface",
                "outline": "M_Custom_Outline",
                "visor": "M_Custom_Visor",
            },
            "materials": {
                "MI_Body": {"master": "surface", "scalars": {"ShadingMode": 1.0}},
                "MI_Lashes": {"master": "masked", "scalars": {"AlphaCutoff": 0.5}},
            },
        }
        self.assertEqual(ue5_mod.validate_preset(legacy_cfg), [])
        resolved = ue5_mod.resolve_master_names(legacy_cfg)
        self.assertEqual(resolved["masked"], "M_CrossShade_Masked")
        self.assertEqual(resolved["surface"], "M_Custom_Surface")

        # Explicit custom masked name is honored; blank string fails validation
        custom_cfg = json.loads(json.dumps(legacy_cfg))
        custom_cfg["masters"]["masked"] = "M_MyCustom_Masked"
        self.assertEqual(ue5_mod.resolve_master_names(custom_cfg)["masked"], "M_MyCustom_Masked")
        self.assertEqual(ue5_mod.validate_preset(custom_cfg), [])

        empty_cfg = json.loads(json.dumps(legacy_cfg))
        empty_cfg["masters"]["masked"] = "   "
        errs = ue5_mod.validate_preset(empty_cfg)
        self.assertTrue(any("masters.masked" in e for e in errs))

    def test_preset_masked_cutout_example_validates_and_dry_run_passes(self) -> None:
        preset_path = REPO_ROOT / "ue5" / "examples" / "preset_masked_cutout.json"
        self.assertTrue(preset_path.is_file(), f"Missing example preset: {preset_path}")
        cfg = json.loads(preset_path.read_text(encoding="utf-8"))
        self.assertEqual(ue5_mod.validate_preset(cfg), [])
        self.assertEqual(cfg["masters"]["masked"], "M_CrossShade_Masked")

        mats = cfg["materials"]
        self.assertTrue(
            any(
                m["master"] == "masked"
                and m.get("scalars", {}).get("AlphaCutoff") == 0.45
                and m.get("scalars", {}).get("ShadingMode") == 1.0
                for m in mats.values()
            )
        )
        self.assertTrue(
            any(
                m["master"] == "masked"
                and m.get("scalars", {}).get("AlphaCutoff") == 0.0
                and m.get("scalars", {}).get("ShadingMode") == 5.0
                for m in mats.values()
            )
        )

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ue5_mod.main(["--config", str(preset_path), "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("Dry run OK", buf.getvalue())

    def test_opacity_mask_cutoff_math_invariants(self) -> None:
        clip_val = 0.5
        # Cutout (AlphaCutoff=0.45): alpha < 0.45 clips, alpha >= 0.45 passes
        self.assertLess((0.44 - 0.45) + 0.5, clip_val)
        self.assertGreaterEqual((0.45 - 0.45) + 0.5, clip_val)
        self.assertGreaterEqual((1.0 - 0.45) + 0.5, clip_val)
        # Two-sided opaque (AlphaCutoff=0.0): every alpha in [0, 1] passes clip >= 0.5
        for alpha in (0.0, 0.01, 0.5, 1.0):
            self.assertGreaterEqual((alpha - 0.0) + 0.5, clip_val)


class TestVRChatBoothArchetypeTemplates(unittest.TestCase):
    @staticmethod
    def _resolve_schema_ref(schema: Dict[str, Any], node: Dict[str, Any]) -> Dict[str, Any]:
        if "$ref" not in node:
            return node
        def_name = node["$ref"].split("#/$defs/", 1)[1]
        return schema["$defs"][def_name]

    def test_all_five_vrchat_booth_templates_validate_and_match_schemas(self) -> None:
        vb_dir = REPO_ROOT / "ue5" / "examples" / "vrchat_booth"
        preset_files = [
            "preset_booth_anime_liltoon.json",
            "preset_vrchat_furry_poiyomi.json",
            "preset_vrchat_cyber_pbr.json",
        ]
        outline_files = [
            "outline_config_booth_anime.json",
            "outline_config_vrchat_furry.json",
        ]

        preset_schema = json.loads((REPO_ROOT / "schemas" / "preset.schema.json").read_text(encoding="utf-8"))
        outline_schema = json.loads(
            (REPO_ROOT / "schemas" / "outline_config.schema.json").read_text(encoding="utf-8")
        )
        allowed_preset_top = set(preset_schema["properties"].keys())
        allowed_masters_keys = set(preset_schema["properties"]["masters"]["properties"].keys())
        role_to_def = {
            "surface": "surfaceMaterialSpec",
            "masked": "maskedMaterialSpec",
            "outline": "outlineMaterialSpec",
            "visor": "visorMaterialSpec",
        }

        for fname in preset_files:
            fpath = vb_dir / fname
            self.assertTrue(fpath.is_file(), f"Missing VRChat/Booth preset template: {fpath}")
            raw = fpath.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF line endings found in {fname}")
            cfg = json.loads(raw.decode("utf-8"))

            self.assertEqual(ue5_mod.validate_preset(cfg), [], f"validate_preset failed on {fname}")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ue5_mod.main(["--config", str(fpath), "--dry-run"])
            self.assertEqual(rc, 0, f"build_materials.py --dry-run failed on {fname}")

            # Stdlib structural validation against schemas/preset.schema.json
            for req in preset_schema["required"]:
                self.assertIn(req, cfg, f"{fname} missing required key {req!r}")
            self.assertTrue(
                set(cfg.keys()).issubset(allowed_preset_top),
                f"{fname} has unknown top-level keys: {set(cfg.keys()) - allowed_preset_top}",
            )
            if "masters" in cfg:
                self.assertTrue(set(cfg["masters"].keys()).issubset(allowed_masters_keys))
            for mi_name, spec in cfg["materials"].items():
                role = ue5_mod.normalize_master_role(spec["master"])
                self.assertIn(role, role_to_def, f"{fname}:{mi_name} invalid master {role!r}")
                spec_def = preset_schema["$defs"][role_to_def[role]]
                allowed_spec_keys = set(spec_def["properties"].keys())
                self.assertTrue(set(spec.keys()).issubset(allowed_spec_keys))
                for group in ("textures", "scalars", "vectors"):
                    group_node = self._resolve_schema_ref(preset_schema, spec_def["properties"][group])
                    allowed_params = set(group_node["properties"].keys())
                    actual_params = set(spec.get(group, {}).keys())
                    self.assertTrue(
                        actual_params.issubset(allowed_params),
                        f"{fname}:{mi_name}.{group} has unknown keys: {actual_params - allowed_params}",
                    )

        allowed_outline_top = set(outline_schema["properties"].keys())
        allowed_slot_keys = set(outline_schema["$defs"]["slotOutlineSpec"]["properties"].keys())
        allowed_island_keys = set(outline_schema["properties"]["exclude_small_islands"]["properties"].keys())

        for fname in outline_files:
            fpath = vb_dir / fname
            self.assertTrue(fpath.is_file(), f"Missing VRChat/Booth outline config: {fpath}")
            raw = fpath.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF line endings found in {fname}")
            cfg = json.loads(raw.decode("utf-8"))

            self.assertEqual(blender_mod.validate_config(cfg), [], f"validate_config failed on {fname}")
            self.assertTrue(
                set(cfg.keys()).issubset(allowed_outline_top),
                f"{fname} has unknown top-level keys: {set(cfg.keys()) - allowed_outline_top}",
            )
            self.assertIn(cfg["width_unit"], outline_schema["properties"]["width_unit"]["enum"])
            for slot_name, slot_spec in cfg.get("slots", {}).items():
                self.assertTrue(
                    set(slot_spec.keys()).issubset(allowed_slot_keys),
                    f"{fname}:slots.{slot_name} has unknown keys",
                )
            if "exclude_small_islands" in cfg:
                self.assertTrue(
                    set(cfg["exclude_small_islands"].keys()).issubset(allowed_island_keys),
                    f"{fname}:exclude_small_islands has unknown keys",
                )

    def test_png_security_bounds_and_preset_path_traversal_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # 1. Crafted IHDR declaring huge dimensions exceeding MAX_PNG_PIXELS must fail before decompression
            huge_ihdr = struct.pack(">IIBBBBB", 20000, 20000, 8, 2, 0, 0, 0)
            huge_png = (
                pack_mod.PNG_SIGNATURE
                + pack_mod._pack_png_chunk(b"IHDR", huge_ihdr)
                + pack_mod._pack_png_chunk(b"IDAT", zlib.compress(b"\x00" * 16))
                + pack_mod._pack_png_chunk(b"IEND", b"")
            )
            huge_path = tdir / "huge_dims.png"
            huge_path.write_bytes(huge_png)
            with self.assertRaises(pack_mod.PNGError):
                pack_mod.read_png_stdlib(huge_path)

            # 2. Crafted IDAT zip-bomb expanding larger than IHDR's expected scanline size must fail bounded
            tiny_ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)  # expected = 2*(1+2*3) = 14 bytes
            bomb_idat = zlib.compress(b"\x00" * 65536, level=9)
            bomb_png = (
                pack_mod.PNG_SIGNATURE
                + pack_mod._pack_png_chunk(b"IHDR", tiny_ihdr)
                + pack_mod._pack_png_chunk(b"IDAT", bomb_idat)
                + pack_mod._pack_png_chunk(b"IEND", b"")
            )
            bomb_path = tdir / "idat_bomb.png"
            bomb_path.write_bytes(bomb_png)
            with self.assertRaises(pack_mod.PNGError):
                pack_mod.read_png_stdlib(bomb_path)

        # 3. Preset validator rejects '..' path traversal and null bytes in UE5 content paths
        bad_preset = {
            "material_dir": "/Game/../Engine/Materials",
            "texture_dir": "/Game/Textures\x00Bad",
            "materials": {"MI_Test": {"master": "surface"}},
        }
        errs = ue5_mod.validate_preset(bad_preset)
        self.assertTrue(any("material_dir" in e and ".." in e for e in errs), f"Missing material_dir traversal error: {errs}")
        self.assertTrue(any("texture_dir" in e for e in errs), f"Missing texture_dir null-byte error: {errs}")


class TestUE50To53CompatibilityFallbacks(unittest.TestCase):
    def test_sky_light_illuminance_fallback_chain(self) -> None:
        class _FakeExpr:
            def __init__(self, cls_name: str, x: int, y: int) -> None:
                self.cls_name = cls_name
                self.x = x
                self.y = y
                self.props: Dict[str, Any] = {}

            def set_editor_property(self, key: str, val: Any) -> None:
                self.props[key] = val

        class _FakeMEL:
            def __init__(self) -> None:
                self.created: List[_FakeExpr] = []

            def create_material_expression(self, _mat: Any, cls: Any, x: int, y: int) -> _FakeExpr:
                expr = _FakeExpr(cls.__name__, x, y)
                self.created.append(expr)
                return expr

        class _OnGround:
            pass

        class _LegacyIlluminance:
            pass

        class _Const3:
            pass

        class _FakeColor:
            def __init__(self, r: float, g: float, b: float, a: float) -> None:
                self.rgba = (r, g, b, a)

        orig_unreal = ue5_mod.unreal
        try:
            # 1. UE 5.4+: prefers MaterialExpressionSkyAtmosphereLightIlluminanceOnGround
            ue5_mod.unreal = types.SimpleNamespace(
                MaterialExpressionSkyAtmosphereLightIlluminanceOnGround=_OnGround,
                MaterialExpressionSkyAtmosphereLightIlluminance=_LegacyIlluminance,
                MaterialExpressionConstant3Vector=_Const3,
                LinearColor=_FakeColor,
            )
            mel1 = _FakeMEL()
            expr1 = ue5_mod._make_sky_light_illuminance(mel1, object(), -1000, -600)
            self.assertEqual(expr1.cls_name, "_OnGround")
            self.assertEqual(expr1.props.get("light_index"), 0)

            # 2. UE 5.0-5.3: falls back to MaterialExpressionSkyAtmosphereLightIlluminance
            ue5_mod.unreal = types.SimpleNamespace(
                MaterialExpressionSkyAtmosphereLightIlluminance=_LegacyIlluminance,
                MaterialExpressionConstant3Vector=_Const3,
                LinearColor=_FakeColor,
            )
            mel2 = _FakeMEL()
            expr2 = ue5_mod._make_sky_light_illuminance(mel2, object(), -1000, -600)
            self.assertEqual(expr2.cls_name, "_LegacyIlluminance")
            self.assertEqual(expr2.props.get("light_index"), 0)

            # 3. Minimal/headless fallback: white Constant3Vector(1, 1, 1, 1)
            ue5_mod.unreal = types.SimpleNamespace(
                MaterialExpressionConstant3Vector=_Const3,
                LinearColor=_FakeColor,
            )
            mel3 = _FakeMEL()
            expr3 = ue5_mod._make_sky_light_illuminance(mel3, object(), -1000, -600)
            self.assertEqual(expr3.cls_name, "_Const3")
            self.assertEqual(expr3.props["constant"].rgba, (1.0, 1.0, 1.0, 1.0))
        finally:
            ue5_mod.unreal = orig_unreal


def _make_mock_unreal_env(*, substrate_enabled: bool, include_substrate_api: bool) -> Tuple[Any, Dict[str, Any]]:
    """Build a self-contained mock `unreal` module that records graph wiring for build_from_config()."""
    state: Dict[str, Any] = {
        "assets": {},
        "masters": {},
        "instances": {},
        "logs": [],
        "warnings": [],
    }

    class _FakeClass:
        def __init__(self, name: str) -> None:
            self._name = name

        def get_name(self) -> str:
            return self._name

    class _FakeColor:
        def __init__(self, r: float, g: float, b: float, a: float) -> None:
            self.r, self.g, self.b, self.a = r, g, b, a

    class _FakeCustomInput:
        def __init__(self) -> None:
            self.input_name = ""

        def set_editor_property(self, key: str, val: Any) -> None:
            setattr(self, key, val)

    class _FakeExpr:
        def __init__(self, mat: Any, cls_name: str, x: int, y: int) -> None:
            self.mat = mat
            self.cls_name = cls_name
            self.x = x
            self.y = y
            self.props: Dict[str, Any] = {}

        def get_class(self) -> _FakeClass:
            return _FakeClass(self.cls_name)

        def set_editor_property(self, key: str, val: Any) -> None:
            self.props[key] = val

        def get_editor_property(self, key: str) -> Any:
            return self.props.get(key)

    class _FakeMaterial:
        def __init__(self, path: str) -> None:
            self.path = path
            self.props: Dict[str, Any] = {}
            self.expressions: List[_FakeExpr] = []
            self.expr_wires: List[Tuple[str, str, str, str]] = []
            self.prop_wires: List[Tuple[str, str, str]] = []
            self.recompiled = False

        def modify(self) -> None:
            pass

        def set_editor_property(self, key: str, val: Any) -> None:
            self.props[key] = val

        def get_editor_property(self, key: str) -> Any:
            return self.props.get(key)

        def get_path_name(self) -> str:
            return f"{self.path}.{self.path.rsplit('/', 1)[-1]}"

    class _FakeMI:
        def __init__(self, path: str) -> None:
            self.path = path
            self.parent: Any = None
            self.textures: Dict[str, Any] = {}
            self.scalars: Dict[str, float] = {}
            self.vectors: Dict[str, Any] = {}

        def modify(self) -> None:
            pass

        def get_path_name(self) -> str:
            return f"{self.path}.{self.path.rsplit('/', 1)[-1]}"

    class _FakeTexture:
        def __init__(self, path: str) -> None:
            self.path = path
            self.props: Dict[str, Any] = {"virtual_texture_streaming": False}

        def get_editor_property(self, key: str) -> Any:
            return self.props[key]

    for eng_path in ue5_mod.ENGINE_DEFAULT_TEXTURES.values():
        state["assets"][eng_path] = _FakeTexture(eng_path)

    class _FakeAT:
        def create_asset(self, name: str, pkg_path: str, asset_cls: Any, _factory: Any) -> Any:
            full = f"{pkg_path.rstrip('/')}/{name}"
            if asset_cls is _FakeMaterial:
                obj = _FakeMaterial(full)
                state["masters"][name] = obj
            else:
                obj = _FakeMI(full)
                state["instances"][name] = obj
            state["assets"][full] = obj
            return obj

    class _FakeEAL:
        @staticmethod
        def does_asset_exist(path: str) -> bool:
            return path in state["assets"]

        @staticmethod
        def load_asset(path: str) -> Any:
            return state["assets"].get(path)

        @staticmethod
        def save_loaded_asset(_asset: Any, only_if_is_dirty: bool = False) -> bool:
            return True

    class _FakeMEL:
        @staticmethod
        def delete_all_material_expressions(mat: _FakeMaterial) -> None:
            mat.expressions.clear()
            mat.expr_wires.clear()
            mat.prop_wires.clear()

        @staticmethod
        def create_material_expression(mat: _FakeMaterial, cls: Any, x: int, y: int) -> _FakeExpr:
            expr = _FakeExpr(mat, cls.__name__, x, y)
            mat.expressions.append(expr)
            return expr

        @staticmethod
        def connect_material_expressions(src: _FakeExpr, src_pin: str, dst: _FakeExpr, dst_pin: str) -> bool:
            src.mat.expr_wires.append((src.cls_name, src_pin, dst.cls_name, dst_pin))
            return True

        @staticmethod
        def connect_material_property(src: _FakeExpr, src_pin: str, prop: str) -> bool:
            src.mat.prop_wires.append((src.cls_name, src_pin, prop))
            return True

        @staticmethod
        def recompile_material(mat: _FakeMaterial) -> None:
            mat.recompiled = True

        @staticmethod
        def get_material_error_expressions(_mat: _FakeMaterial) -> List[Any]:
            return []

        @staticmethod
        def get_static_switch_parameter_names(_mat: Any) -> List[str]:
            return []

        @staticmethod
        def get_scalar_parameter_names(mat: _FakeMaterial) -> List[str]:
            return [
                e.props["parameter_name"]
                for e in mat.expressions
                if e.cls_name == "MaterialExpressionScalarParameter"
            ]

        @staticmethod
        def get_vector_parameter_names(mat: _FakeMaterial) -> List[str]:
            return [
                e.props["parameter_name"]
                for e in mat.expressions
                if e.cls_name == "MaterialExpressionVectorParameter"
            ]

        @staticmethod
        def get_texture_parameter_names(mat: _FakeMaterial) -> List[str]:
            return [
                e.props["parameter_name"]
                for e in mat.expressions
                if e.cls_name == "MaterialExpressionTextureSampleParameter2D"
            ]

        @staticmethod
        def clear_all_material_instance_parameters(mi: _FakeMI) -> None:
            mi.textures.clear()
            mi.scalars.clear()
            mi.vectors.clear()

        @staticmethod
        def set_material_instance_parent(mi: _FakeMI, parent: _FakeMaterial) -> None:
            mi.parent = parent

        @staticmethod
        def update_material_instance(_mi: _FakeMI) -> None:
            pass

        @staticmethod
        def set_material_instance_texture_parameter_value(mi: _FakeMI, name: str, val: Any) -> bool:
            mi.textures[name] = val
            return True

        @staticmethod
        def set_material_instance_scalar_parameter_value(mi: _FakeMI, name: str, val: float) -> bool:
            mi.scalars[name] = val
            return True

        @staticmethod
        def set_material_instance_vector_parameter_value(mi: _FakeMI, name: str, val: Any) -> bool:
            mi.vectors[name] = val
            return True

    expr_names = [
        "MaterialExpressionScalarParameter",
        "MaterialExpressionVectorParameter",
        "MaterialExpressionTextureSampleParameter2D",
        "MaterialExpressionComponentMask",
        "MaterialExpressionConstant",
        "MaterialExpressionConstant3Vector",
        "MaterialExpressionOneMinus",
        "MaterialExpressionLinearInterpolate",
        "MaterialExpressionNormalize",
        "MaterialExpressionTransform",
        "MaterialExpressionTwoSidedSign",
        "MaterialExpressionMultiply",
        "MaterialExpressionSubtract",
        "MaterialExpressionAdd",
        "MaterialExpressionSkyAtmosphereLightDirection",
        "MaterialExpressionSkyAtmosphereLightIlluminanceOnGround",
        "MaterialExpressionCameraVectorWS",
        "MaterialExpressionVertexNormalWS",
        "MaterialExpressionCustom",
        "MaterialExpressionAppendVector",
        "MaterialExpressionEyeAdaptationInverse",
        "MaterialExpressionClamp",
    ]
    if include_substrate_api:
        expr_names.extend(
            [
                "MaterialExpressionSubstrateMetalnessToDiffuseAlbedoF0",
                "MaterialExpressionSubstrateSlabBSDF",
                "MaterialExpressionSubstrateUnlitBSDF",
            ]
        )

    mat_prop_attrs: Dict[str, str] = {
        "MP_BASE_COLOR": "MP_BASE_COLOR",
        "MP_METALLIC": "MP_METALLIC",
        "MP_ROUGHNESS": "MP_ROUGHNESS",
        "MP_AMBIENT_OCCLUSION": "MP_AMBIENT_OCCLUSION",
        "MP_NORMAL": "MP_NORMAL",
        "MP_EMISSIVE_COLOR": "MP_EMISSIVE_COLOR",
        "MP_OPACITY": "MP_OPACITY",
        "MP_OPACITY_MASK": "MP_OPACITY_MASK",
    }
    if include_substrate_api:
        mat_prop_attrs["MP_FRONT_MATERIAL"] = "MP_FRONT_MATERIAL"

    ns: Dict[str, Any] = {
        "Material": _FakeMaterial,
        "MaterialFactoryNew": object,
        "MaterialInstanceConstant": _FakeMI,
        "MaterialInstanceConstantFactoryNew": object,
        "LinearColor": _FakeColor,
        "CustomInput": _FakeCustomInput,
        "AssetToolsHelpers": types.SimpleNamespace(get_asset_tools=lambda: _FakeAT()),
        "MaterialEditingLibrary": _FakeMEL,
        "EditorAssetLibrary": _FakeEAL,
        "SystemLibrary": types.SimpleNamespace(
            get_console_variable_int_value=lambda name: (1 if substrate_enabled else 0)
            if name == "r.Substrate"
            else 0
        ),
        "MaterialShadingModel": types.SimpleNamespace(
            MSM_DEFAULT_LIT="MSM_DEFAULT_LIT",
            MSM_UNLIT="MSM_UNLIT",
        ),
        "BlendMode": types.SimpleNamespace(
            BLEND_OPAQUE="BLEND_OPAQUE",
            BLEND_MASKED="BLEND_MASKED",
            BLEND_TRANSLUCENT="BLEND_TRANSLUCENT",
        ),
        "MaterialSamplerType": types.SimpleNamespace(
            SAMPLERTYPE_COLOR="SAMPLERTYPE_COLOR",
            SAMPLERTYPE_LINEAR_COLOR="SAMPLERTYPE_LINEAR_COLOR",
            SAMPLERTYPE_NORMAL="SAMPLERTYPE_NORMAL",
        ),
        "MaterialVectorCoordTransformSource": types.SimpleNamespace(
            TRANSFORMSOURCE_TANGENT="TRANSFORMSOURCE_TANGENT",
            TRANSFORMSOURCE_LOCAL="TRANSFORMSOURCE_LOCAL",
        ),
        "MaterialVectorCoordTransform": types.SimpleNamespace(
            TRANSFORM_WORLD="TRANSFORM_WORLD",
        ),
        "CustomMaterialOutputType": types.SimpleNamespace(
            CMOT_FLOAT2="CMOT_FLOAT2",
            CMOT_FLOAT3="CMOT_FLOAT3",
            CMOT_FLOAT4="CMOT_FLOAT4",
        ),
        "MaterialProperty": types.SimpleNamespace(**mat_prop_attrs),
        "log": lambda msg: state["logs"].append(str(msg)),
        "log_warning": lambda msg: state["warnings"].append(str(msg)),
    }
    for ename in expr_names:
        ns[ename] = type(ename, (), {})

    return types.SimpleNamespace(**ns), state


class TestMaterialBackendAndSubstrateGraph(unittest.TestCase):
    def test_validate_preset_material_backend_and_cli_override(self) -> None:
        base_cfg: Dict[str, Any] = {
            "material_dir": "/Game/Hero/Materials",
            "materials": {"MI_Body": {"master": "surface", "scalars": {"ShadingMode": 1.0}}},
        }
        self.assertEqual(ue5_mod.validate_preset(base_cfg), [])
        for valid_backend in ("auto", "legacy", "substrate"):
            cfg = dict(base_cfg, material_backend=valid_backend)
            self.assertEqual(ue5_mod.validate_preset(cfg), [])

        for invalid_backend in ("dx12", "", True, 1):
            cfg = dict(base_cfg, material_backend=invalid_backend)
            errs = ue5_mod.validate_preset(cfg)
            self.assertTrue(any("material_backend" in e for e in errs), f"Expected error for {invalid_backend!r}")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "preset.json"
            p.write_text(json.dumps(base_cfg), encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ue5_mod.main(["--config", str(p), "--material-backend", "substrate", "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertIn("material_backend=substrate", buf.getvalue())

    def test_resolve_material_backend_matrix(self) -> None:
        orig_unreal = ue5_mod.unreal
        try:
            # 1. UE 5.0-5.6 (no Substrate API, r.Substrate=0)
            ue5_mod.unreal, _ = _make_mock_unreal_env(substrate_enabled=False, include_substrate_api=False)
            self.assertFalse(ue5_mod.detect_substrate_enabled())
            self.assertEqual(ue5_mod.resolve_material_backend("auto"), "legacy")
            self.assertEqual(ue5_mod.resolve_material_backend("legacy"), "legacy")
            with self.assertRaises(RuntimeError) as ctx_old:
                ue5_mod.resolve_material_backend("substrate")
            self.assertIn("UE 5.7+", str(ctx_old.exception))

            # 2. UE 5.7-5.9 with r.Substrate=0 (default game template)
            ue5_mod.unreal, _ = _make_mock_unreal_env(substrate_enabled=False, include_substrate_api=True)
            self.assertFalse(ue5_mod.detect_substrate_enabled())
            self.assertEqual(ue5_mod.resolve_material_backend("auto"), "legacy")
            self.assertEqual(ue5_mod.resolve_material_backend("legacy"), "legacy")
            with self.assertRaises(RuntimeError) as ctx_off:
                ue5_mod.resolve_material_backend("substrate")
            self.assertIn("r.Substrate", str(ctx_off.exception))

            # 3. UE 5.7-5.9 with r.Substrate=1 (Substrate project)
            ue5_mod.unreal, _ = _make_mock_unreal_env(substrate_enabled=True, include_substrate_api=True)
            self.assertTrue(ue5_mod.detect_substrate_enabled())
            self.assertEqual(ue5_mod.resolve_material_backend("auto"), "substrate")
            self.assertEqual(ue5_mod.resolve_material_backend("substrate"), "substrate")
            with self.assertRaises(RuntimeError) as ctx_leg:
                ue5_mod.resolve_material_backend("legacy")
            self.assertIn("r.Substrate=1", str(ctx_leg.exception))
            self.assertIn("substrate", str(ctx_leg.exception))

            # 4. Unexpected runtime with r.Substrate=1 but missing Substrate API
            ue5_mod.unreal, _ = _make_mock_unreal_env(substrate_enabled=True, include_substrate_api=False)
            with self.assertRaises(RuntimeError) as ctx_miss:
                ue5_mod.resolve_material_backend("auto")
            self.assertIn("MP_FRONT_MATERIAL", str(ctx_miss.exception))
        finally:
            ue5_mod.unreal = orig_unreal

    def test_build_from_config_legacy_and_substrate_graph_wiring(self) -> None:
        preset: Dict[str, Any] = {
            "material_dir": "/Game/Verify/Materials",
            "material_backend": "auto",
            "materials": {
                "MI_Body": {
                    "master": "surface",
                    "textures": {"Bc": "/Engine/EngineResources/WhiteSquareTexture"},
                    "scalars": {"ShadingMode": 1.0, "PBRMix": 0.15},
                },
                "MI_Lashes": {
                    "master": "masked",
                    "textures": {"Bc": "/Engine/EngineResources/WhiteSquareTexture"},
                    "scalars": {"ShadingMode": 1.0, "AlphaCutoff": 0.45},
                },
                "MI_Visor": {
                    "master": "visor",
                    "textures": {
                        "Bc": "/Engine/EngineResources/WhiteSquareTexture",
                        "MatCap": "/Engine/EngineResources/WhiteSquareTexture",
                    },
                    "scalars": {"OpacityVal": 0.3},
                },
                "MI_Outline": {
                    "master": "outline",
                    "scalars": {"OutlineTintMix": 0.4},
                },
            },
        }

        orig_unreal = ue5_mod.unreal
        try:
            # --- Legacy run (r.Substrate=0) ---
            ue5_mod.unreal, state_leg = _make_mock_unreal_env(
                substrate_enabled=False, include_substrate_api=True
            )
            rep_leg = ue5_mod.build_from_config(preset)
            self.assertEqual(rep_leg["material_backend"], "legacy")
            self.assertEqual(len(rep_leg["masters"]), 4)
            self.assertEqual(len(rep_leg["instances"]), 4)

            surf_leg = state_leg["masters"]["M_CrossShade_Surface"]
            surf_leg_props = {p for _, _, p in surf_leg.prop_wires}
            self.assertEqual(
                surf_leg_props,
                {
                    "MP_BASE_COLOR",
                    "MP_METALLIC",
                    "MP_ROUGHNESS",
                    "MP_AMBIENT_OCCLUSION",
                    "MP_NORMAL",
                    "MP_EMISSIVE_COLOR",
                },
            )
            self.assertNotIn("MP_FRONT_MATERIAL", surf_leg_props)

            masked_leg = state_leg["masters"]["M_CrossShade_Masked"]
            self.assertIn("MP_OPACITY_MASK", {p for _, _, p in masked_leg.prop_wires})
            self.assertTrue(any(e.cls_name == "MaterialExpressionTwoSidedSign" for e in masked_leg.expressions))

            visor_leg = state_leg["masters"]["M_CrossShade_Visor"]
            self.assertEqual({p for _, _, p in visor_leg.prop_wires}, {"MP_EMISSIVE_COLOR", "MP_OPACITY"})

            outline_leg = state_leg["masters"]["M_CrossShade_Outline"]
            self.assertEqual({p for _, _, p in outline_leg.prop_wires}, {"MP_EMISSIVE_COLOR"})

            # --- Substrate run (r.Substrate=1) ---
            ue5_mod.unreal, state_sub = _make_mock_unreal_env(
                substrate_enabled=True, include_substrate_api=True
            )
            rep_sub = ue5_mod.build_from_config(preset)
            self.assertEqual(rep_sub["material_backend"], "substrate")
            self.assertEqual(len(rep_sub["masters"]), 4)
            self.assertEqual(len(rep_sub["instances"]), 4)

            # Surface: MetalnessToDiffuseAlbedoF0 -> SlabBSDF -> MP_FRONT_MATERIAL + MP_AMBIENT_OCCLUSION
            surf_sub = state_sub["masters"]["M_CrossShade_Surface"]
            self.assertEqual({p for _, _, p in surf_sub.prop_wires}, {"MP_FRONT_MATERIAL", "MP_AMBIENT_OCCLUSION"})
            self.assertIn(
                (
                    "MaterialExpressionSubstrateMetalnessToDiffuseAlbedoF0",
                    "DiffuseAlbedo",
                    "MaterialExpressionSubstrateSlabBSDF",
                    "Diffuse Albedo",
                ),
                surf_sub.expr_wires,
            )
            self.assertIn(
                (
                    "MaterialExpressionSubstrateMetalnessToDiffuseAlbedoF0",
                    "F0",
                    "MaterialExpressionSubstrateSlabBSDF",
                    "F0",
                ),
                surf_sub.expr_wires,
            )
            self.assertIn(
                ("MaterialExpressionClamp", "", "MaterialExpressionSubstrateSlabBSDF", "Emissive Color"),
                surf_sub.expr_wires,
            )
            self.assertIn(
                ("MaterialExpressionNormalize", "", "MaterialExpressionSubstrateSlabBSDF", "Normal"),
                surf_sub.expr_wires,
            )

            # Masked: adds MP_OPACITY_MASK + TwoSidedSign
            masked_sub = state_sub["masters"]["M_CrossShade_Masked"]
            self.assertEqual(
                {p for _, _, p in masked_sub.prop_wires},
                {"MP_FRONT_MATERIAL", "MP_AMBIENT_OCCLUSION", "MP_OPACITY_MASK"},
            )
            self.assertTrue(any(e.cls_name == "MaterialExpressionTwoSidedSign" for e in masked_sub.expressions))

            # Outline: SubstrateUnlitBSDF("EmissiveColor") -> MP_FRONT_MATERIAL
            outline_sub = state_sub["masters"]["M_CrossShade_Outline"]
            self.assertEqual({p for _, _, p in outline_sub.prop_wires}, {"MP_FRONT_MATERIAL"})
            self.assertIn(
                ("MaterialExpressionClamp", "", "MaterialExpressionSubstrateUnlitBSDF", "EmissiveColor"),
                outline_sub.expr_wires,
            )

            # Visor: premultiplied EmissiveColor + OneMinus TransmittanceColor directly into SubstrateUnlitBSDF
            visor_sub = state_sub["masters"]["M_CrossShade_Visor"]
            self.assertEqual({p for _, _, p in visor_sub.prop_wires}, {"MP_FRONT_MATERIAL"})
            self.assertIn(
                ("MaterialExpressionMultiply", "", "MaterialExpressionSubstrateUnlitBSDF", "EmissiveColor"),
                visor_sub.expr_wires,
            )
            self.assertIn(
                ("MaterialExpressionOneMinus", "", "MaterialExpressionSubstrateUnlitBSDF", "TransmittanceColor"),
                visor_sub.expr_wires,
            )
            self.assertFalse(
                any(e.cls_name == "MaterialExpressionSubstrateWeight" for e in visor_sub.expressions)
            )

            # All 4 Substrate masters wire EyeAdaptationInverse via "" pin and have 0 static switches
            for mname, mobj in state_sub["masters"].items():
                self.assertTrue(
                    any(dst == "MaterialExpressionEyeAdaptationInverse" and dp == "" for _, _, dst, dp in mobj.expr_wires),
                    f"{mname} must connect EyeAdaptationInverse via '' pin",
                )
                self.assertEqual(rep_sub["masters"][mname]["static_switches"], [])
            for iname, iinfo in rep_sub["instances"].items():
                self.assertEqual(iinfo["static_switch_count"], 0, f"{iname} must have 0 static switches")
        finally:
            ue5_mod.unreal = orig_unreal


if __name__ == "__main__":
    unittest.main()
