#!/usr/bin/env python3
"""Pack Unity PBR maps into UE5 linear MRO PNGs and convert OpenGL normals to DirectX (stdlib only).

Builds UE5-ready linear 8-bit RGB `MRO` textures (`R=Metallic`, `G=Roughness`, `B=AO`) from
separate Unity metallic, roughness or smoothness (`Roughness = 1 - Smoothness`), and ambient
occlusion PNG textures, with scalar fallbacks and per-map channel selectors. Also converts
Unity OpenGL (+Y) tangent-space normal maps to Unreal Engine DirectX (-Y) normal maps by
inverting the green channel (`G = 255 - G`).

Zero third-party dependencies are required for standard 8-bit non-interlaced PNGs (Grayscale,
RGB, Grayscale+Alpha, and RGBA across all 5 PNG scanline filters: None, Sub, Up, Average,
and Paeth). When Pillow (`PIL.Image`) is installed and `--stdlib-only` is not set, 16-bit,
interlaced, palette/indexed PNGs, and non-PNG image formats are read automatically via Pillow
fallback.

Usage:
    # Pack separate maps (inverting Unity smoothness into UE5 roughness)
    python tools/pack_mro.py \
        --metallic Armor_Metallic.png \
        --smoothness Armor_Smoothness.png \
        --ao Armor_AO.png \
        --output T_Armor_MRO.png

    # Pack from Unity Standard _MetallicGlossMap (R=Metallic, A=Smoothness) + separate AO
    python tools/pack_mro.py \
        --metallic Armor_MetallicGloss.png --metallic-channel r \
        --smoothness Armor_MetallicGloss.png --smoothness-channel a \
        --ao Armor_AO.png \
        --output T_Armor_MRO.png

    # Convert a Unity OpenGL (+Y) normal map to UE5 DirectX (-Y)
    python tools/pack_mro.py \
        --flip-normal-y Armor_Normal_GL.png \
        --normal-output T_Armor_N.png
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

COLOR_TYPE_GRAY = 0
COLOR_TYPE_RGB = 2
COLOR_TYPE_PALETTE = 3
COLOR_TYPE_GRAY_ALPHA = 4
COLOR_TYPE_RGBA = 6

COLOR_TYPE_CHANNELS: Dict[int, int] = {
    COLOR_TYPE_GRAY: 1,
    COLOR_TYPE_RGB: 3,
    COLOR_TYPE_GRAY_ALPHA: 2,
    COLOR_TYPE_RGBA: 4,
}

VALID_CHANNELS = ("r", "g", "b", "a", "l")
_INVERT_LUT = bytes(range(255, -1, -1))

# Defense-in-depth limits against crafted PNG decompression bombs (up to 8192x8192 = 64 MP).
MAX_PNG_DIMENSION = 16384
MAX_PNG_PIXELS = 67_108_864


class PNGError(ValueError):
    """Raised when a PNG file is malformed or corrupted."""


class UnsupportedPNGError(PNGError):
    """Raised when a PNG uses features outside the pure-stdlib 8-bit reader."""


class Image8:
    """In-memory 8-bit image normalized to tightly packed RGBA bytes (width * height * 4)."""

    __slots__ = ("width", "height", "rgba", "source_channels", "backend")

    def __init__(
        self,
        width: int,
        height: int,
        rgba: bytes,
        source_channels: int = 4,
        backend: str = "stdlib",
    ) -> None:
        self.width = width
        self.height = height
        self.rgba = rgba
        self.source_channels = source_channels
        self.backend = backend

    @property
    def has_alpha(self) -> bool:
        return self.source_channels in (2, 4)

    def __repr__(self) -> str:
        return (
            f"Image8(width={self.width}, height={self.height}, "
            f"source_channels={self.source_channels}, backend={self.backend!r})"
        )


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> bytearray:
    stride = width * bpp
    expected = height * (1 + stride)
    if len(raw) != expected:
        raise PNGError(
            f"Decompressed PNG data size mismatch: got {len(raw)} bytes, expected {expected}"
        )

    out = bytearray(height * stride)
    prev = bytearray(stride)
    paeth = _paeth_predictor

    src_pos = 0
    dst_pos = 0
    for _y in range(height):
        ftype = raw[src_pos]
        src_pos += 1
        scan = raw[src_pos : src_pos + stride]
        src_pos += stride

        if ftype == 0:  # None
            recon = bytearray(scan)
        elif ftype == 1:  # Sub
            recon = bytearray(stride)
            for i in range(bpp):
                recon[i] = scan[i]
            for i in range(bpp, stride):
                recon[i] = (scan[i] + recon[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            recon = bytearray(stride)
            for i in range(stride):
                recon[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            recon = bytearray(stride)
            for i in range(bpp):
                recon[i] = (scan[i] + (prev[i] >> 1)) & 0xFF
            for i in range(bpp, stride):
                recon[i] = (scan[i] + ((recon[i - bpp] + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            recon = bytearray(stride)
            for i in range(bpp):
                recon[i] = (scan[i] + paeth(0, prev[i], 0)) & 0xFF
            for i in range(bpp, stride):
                recon[i] = (
                    scan[i] + paeth(recon[i - bpp], prev[i], prev[i - bpp])
                ) & 0xFF
        else:
            raise PNGError(f"Invalid PNG scanline filter type: {ftype}")

        out[dst_pos : dst_pos + stride] = recon
        dst_pos += stride
        prev = recon

    return out


def _filter_scanlines(
    pixels: bytes, width: int, height: int, bpp: int, filter_type: int = 0
) -> bytes:
    if filter_type not in (0, 1, 2, 3, 4):
        raise ValueError(f"Unsupported PNG filter_type {filter_type}; expected 0..4")

    stride = width * bpp
    expected = height * stride
    if len(pixels) != expected:
        raise ValueError(
            f"Pixel buffer size mismatch: got {len(pixels)} bytes, expected {expected}"
        )

    out = bytearray(height * (1 + stride))
    prev = bytes(stride)
    paeth = _paeth_predictor

    src_pos = 0
    dst_pos = 0
    for _y in range(height):
        row = pixels[src_pos : src_pos + stride]
        src_pos += stride

        out[dst_pos] = filter_type
        dst_pos += 1

        if filter_type == 0:
            out[dst_pos : dst_pos + stride] = row
        elif filter_type == 1:
            for i in range(bpp):
                out[dst_pos + i] = row[i]
            for i in range(bpp, stride):
                out[dst_pos + i] = (row[i] - row[i - bpp]) & 0xFF
        elif filter_type == 2:
            for i in range(stride):
                out[dst_pos + i] = (row[i] - prev[i]) & 0xFF
        elif filter_type == 3:
            for i in range(bpp):
                out[dst_pos + i] = (row[i] - (prev[i] >> 1)) & 0xFF
            for i in range(bpp, stride):
                out[dst_pos + i] = (row[i] - ((row[i - bpp] + prev[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(bpp):
                out[dst_pos + i] = (row[i] - paeth(0, prev[i], 0)) & 0xFF
            for i in range(bpp, stride):
                out[dst_pos + i] = (
                    row[i] - paeth(row[i - bpp], prev[i], prev[i - bpp])
                ) & 0xFF

        dst_pos += stride
        prev = row

    return bytes(out)


def _expand_to_rgba(
    raw_pixels: bytearray,
    width: int,
    height: int,
    color_type: int,
    trns: Optional[bytes] = None,
) -> Tuple[bytes, int]:
    num_pixels = width * height
    if color_type == COLOR_TYPE_RGBA:
        return bytes(raw_pixels), 4

    rgba = bytearray(num_pixels * 4)
    if color_type == COLOR_TYPE_RGB:
        trns_rgb: Optional[Tuple[int, int, int]] = None
        if trns is not None and len(trns) == 6:
            r16, g16, b16 = struct.unpack(">HHH", trns)
            trns_rgb = (r16 & 0xFF, g16 & 0xFF, b16 & 0xFF)
        rgba[0::4] = raw_pixels[0::3]
        rgba[1::4] = raw_pixels[1::3]
        rgba[2::4] = raw_pixels[2::3]
        rgba[3::4] = b"\xff" * num_pixels
        if trns_rgb is not None:
            tr, tg, tb = trns_rgb
            for idx in range(0, num_pixels * 4, 4):
                if rgba[idx] == tr and rgba[idx + 1] == tg and rgba[idx + 2] == tb:
                    rgba[idx + 3] = 0
            return bytes(rgba), 4
        return bytes(rgba), 3

    if color_type == COLOR_TYPE_GRAY:
        trns_g: Optional[int] = None
        if trns is not None and len(trns) == 2:
            trns_g = struct.unpack(">H", trns)[0] & 0xFF
        rgba[0::4] = raw_pixels
        rgba[1::4] = raw_pixels
        rgba[2::4] = raw_pixels
        rgba[3::4] = b"\xff" * num_pixels
        if trns_g is not None:
            for idx in range(0, num_pixels * 4, 4):
                if rgba[idx] == trns_g:
                    rgba[idx + 3] = 0
            return bytes(rgba), 2
        return bytes(rgba), 1

    if color_type == COLOR_TYPE_GRAY_ALPHA:
        gray = raw_pixels[0::2]
        alpha = raw_pixels[1::2]
        rgba[0::4] = gray
        rgba[1::4] = gray
        rgba[2::4] = gray
        rgba[3::4] = alpha
        return bytes(rgba), 2

    raise UnsupportedPNGError(f"Unsupported PNG color type: {color_type}")


def read_png_stdlib(path: Path) -> Image8:
    """Decode a standard 8-bit non-interlaced PNG using only Python stdlib (`zlib` + `struct`)."""
    data = Path(path).read_bytes()
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise UnsupportedPNGError(f"Not a PNG file (invalid signature): {path}")

    pos = 8
    width = 0
    height = 0
    bit_depth = 0
    color_type = -1
    ihdr_seen = False
    iend_seen = False
    idat_chunks: List[bytes] = []
    trns_chunk: Optional[bytes] = None

    while pos < len(data):
        if pos + 12 > len(data):
            raise PNGError(f"Truncated PNG chunk header in {path}")
        chunk_len, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        if pos + chunk_len + 4 > len(data):
            raise PNGError(f"Truncated PNG chunk '{chunk_type!r}' in {path}")
        chunk_data = data[pos : pos + chunk_len]
        pos += chunk_len
        (expected_crc,) = struct.unpack(">I", data[pos : pos + 4])
        pos += 4

        actual_crc = zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise PNGError(
                f"CRC mismatch in chunk {chunk_type.decode('ascii', 'replace')} of {path}: "
                f"expected 0x{expected_crc:08x}, got 0x{actual_crc:08x}"
            )

        if chunk_type == b"IHDR":
            if ihdr_seen or chunk_len != 13:
                raise PNGError(f"Malformed IHDR chunk in {path}")
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            if width <= 0 or height <= 0:
                raise PNGError(f"Invalid PNG dimensions {width}x{height} in {path}")
            if width > MAX_PNG_DIMENSION or height > MAX_PNG_DIMENSION or (width * height) > MAX_PNG_PIXELS:
                raise PNGError(
                    f"PNG dimensions {width}x{height} ({width * height:,} pixels) exceed safety limit "
                    f"(max {MAX_PNG_DIMENSION} per side, {MAX_PNG_PIXELS:,} total pixels) in {path}"
                )
            if comp != 0 or filt != 0:
                raise PNGError(
                    f"Invalid PNG compression/filter method ({comp}/{filt}) in {path}"
                )
            if interlace != 0:
                raise UnsupportedPNGError(
                    f"Interlaced PNG (method={interlace}) is not supported by stdlib reader: {path}"
                )
            if bit_depth != 8:
                raise UnsupportedPNGError(
                    f"PNG bit depth {bit_depth} is not supported by stdlib reader (expected 8): {path}"
                )
            if color_type not in COLOR_TYPE_CHANNELS:
                raise UnsupportedPNGError(
                    f"PNG color type {color_type} is not supported by stdlib reader: {path}"
                )
            ihdr_seen = True
        elif chunk_type == b"IDAT":
            if not ihdr_seen:
                raise PNGError(f"IDAT appeared before IHDR in {path}")
            idat_chunks.append(chunk_data)
        elif chunk_type == b"tRNS":
            trns_chunk = chunk_data
        elif chunk_type == b"IEND":
            iend_seen = True
            break

    if not ihdr_seen or not iend_seen or not idat_chunks:
        raise PNGError(f"Incomplete PNG structure (missing IHDR/IDAT/IEND) in {path}")

    bpp = COLOR_TYPE_CHANNELS[color_type]
    expected_raw = height * (1 + width * bpp)
    try:
        decomp = zlib.decompressobj()
        decompressed = decomp.decompress(b"".join(idat_chunks), expected_raw + 1)
        if decomp.unconsumed_tail or len(decompressed) > expected_raw:
            raise PNGError(
                f"Decompressed IDAT stream exceeds expected {expected_raw} bytes in {path}"
            )
        tail = decomp.flush(expected_raw + 1 - len(decompressed))
        decompressed += tail
        if len(decompressed) > expected_raw:
            raise PNGError(
                f"Decompressed IDAT stream exceeds expected {expected_raw} bytes in {path}"
            )
        if not decomp.eof:
            raise PNGError(f"Truncated zlib stream in IDAT of {path}")
    except zlib.error as exc:
        raise PNGError(f"Failed to decompress IDAT stream in {path}: {exc}") from exc

    raw_pixels = _unfilter_scanlines(decompressed, width, height, bpp)
    rgba, src_channels = _expand_to_rgba(raw_pixels, width, height, color_type, trns=trns_chunk)
    return Image8(
        width=width,
        height=height,
        rgba=rgba,
        source_channels=src_channels,
        backend="stdlib",
    )


def _pack_png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)


def write_png_stdlib(
    path: Path,
    width: int,
    height: int,
    pixels: bytes,
    *,
    color_type: int = COLOR_TYPE_RGB,
    filter_type: int = 0,
    compress_level: int = 6,
) -> None:
    """Write a linear 8-bit non-interlaced PNG using only Python stdlib (`zlib` + `struct`).

    Omits `sRGB` and `gAMA` chunks so Unreal Engine and image tools treat the data as raw linear
    8-bit channels.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid PNG dimensions: {width}x{height}")
    if color_type not in COLOR_TYPE_CHANNELS:
        raise ValueError(f"Unsupported output PNG color_type: {color_type}")

    bpp = COLOR_TYPE_CHANNELS[color_type]
    filtered = _filter_scanlines(pixels, width, height, bpp, filter_type=filter_type)
    compressed = zlib.compress(filtered, level=compress_level)

    ihdr_payload = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    png_bytes = (
        PNG_SIGNATURE
        + _pack_png_chunk(b"IHDR", ihdr_payload)
        + _pack_png_chunk(b"IDAT", compressed)
        + _pack_png_chunk(b"IEND", b"")
    )

    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png_bytes)


def _read_image_pillow(path: Path) -> Image8:
    from PIL import Image  # type: ignore

    with Image.open(path) as img:
        w, h = img.size
        if w <= 0 or h <= 0:
            raise PNGError(f"Invalid image dimensions {w}x{h} in {path}")
        if w > MAX_PNG_DIMENSION or h > MAX_PNG_DIMENSION or (w * h) > MAX_PNG_PIXELS:
            raise PNGError(
                f"Image dimensions {w}x{h} ({w * h:,} pixels) exceed safety limit "
                f"(max {MAX_PNG_DIMENSION} per side, {MAX_PNG_PIXELS:,} total pixels) in {path}"
            )
        orig_mode = img.mode
        if orig_mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
            # Down-sample 16-bit grayscale to 8-bit cleanly rather than clamping at 255
            scaled = img.point(lambda v: max(0, min(255, int(v) >> 8)), mode="L")
            rgba_img = scaled.convert("RGBA")
            src_channels = 1
        else:
            if orig_mode == "L":
                src_channels = 1
            elif orig_mode == "LA":
                src_channels = 2
            elif orig_mode == "RGB":
                src_channels = 3
            elif orig_mode == "RGBA":
                src_channels = 4
            elif orig_mode == "P":
                src_channels = 4 if "transparency" in img.info else 3
            else:
                src_channels = 4 if "A" in img.getbands() else 3
            rgba_img = img.convert("RGBA")

        width, height = rgba_img.size
        rgba_bytes = rgba_img.tobytes()
    return Image8(
        width=width,
        height=height,
        rgba=rgba_bytes,
        source_channels=src_channels,
        backend="pillow",
    )


def read_image(path: Path, *, stdlib_only: bool = False) -> Image8:
    """Read an image via pure-Python stdlib PNG decoder, optionally falling back to Pillow."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Input image not found: {p}")

    try:
        return read_png_stdlib(p)
    except UnsupportedPNGError as exc:
        if stdlib_only:
            raise
        try:
            return _read_image_pillow(p)
        except ImportError:
            raise UnsupportedPNGError(
                f"{exc}. Install Pillow (`pip install pillow`) to decode 16-bit, interlaced, "
                f"palette PNGs, or non-PNG formats, or re-save as an 8-bit non-interlaced PNG."
            ) from exc


def scalar_to_u8(value: float, name: str) -> int:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0], got {value!r}")
    if value < 0.0 or value > 1.0:
        raise ValueError(f"{name} must be in [0.0, 1.0], got {value}")
    return int(round(value * 255.0))


def extract_channel(img: Image8, channel: str, *, invert: bool = False) -> bytes:
    """Extract a single 8-bit channel (`r`, `g`, `b`, `a`, or `l` luminance) from an Image8."""
    ch = channel.lower()
    if ch not in VALID_CHANNELS:
        raise ValueError(f"Invalid channel {channel!r}; expected one of {VALID_CHANNELS}")

    rgba = img.rgba
    if ch == "r":
        plane = bytearray(rgba[0::4])
    elif ch == "g":
        plane = bytearray(rgba[1::4])
    elif ch == "b":
        plane = bytearray(rgba[2::4])
    elif ch == "a":
        plane = bytearray(rgba[3::4])
    else:  # luminance
        num_pixels = img.width * img.height
        plane = bytearray(num_pixels)
        for i in range(num_pixels):
            base = i * 4
            lum = int(
                round(
                    0.2126 * rgba[base]
                    + 0.7152 * rgba[base + 1]
                    + 0.0722 * rgba[base + 2]
                )
            )
            plane[i] = 255 if lum > 255 else (0 if lum < 0 else lum)

    if invert:
        return bytes(plane).translate(_INVERT_LUT)

    return bytes(plane)


def parse_size(size_str: str) -> Tuple[int, int]:
    cleaned = size_str.lower().strip()
    if "x" not in cleaned:
        raise ValueError(f"Invalid --size {size_str!r}; expected WIDTHxHEIGHT (e.g. 64x64)")
    w_str, h_str = cleaned.split("x", 1)
    width = int(w_str)
    height = int(h_str)
    if width <= 0 or height <= 0:
        raise ValueError(f"--size dimensions must be positive, got {width}x{height}")
    return width, height


def pack_mro(
    *,
    output: Path,
    metallic: Optional[Path] = None,
    roughness: Optional[Path] = None,
    smoothness: Optional[Path] = None,
    ao: Optional[Path] = None,
    metallic_channel: str = "r",
    roughness_channel: str = "r",
    ao_channel: str = "r",
    metallic_default: float = 0.0,
    roughness_default: float = 0.5,
    ao_default: float = 1.0,
    size: Optional[Tuple[int, int]] = None,
    stdlib_only: bool = False,
    filter_type: int = 0,
) -> Dict[str, Any]:
    """Pack separate PBR maps/defaults into a single linear 8-bit RGB MRO PNG."""
    if roughness is not None and smoothness is not None:
        raise ValueError("Specify at most one of --roughness or --smoothness, not both.")

    m_def_u8 = scalar_to_u8(metallic_default, "metallic_default")
    r_def_u8 = scalar_to_u8(roughness_default, "roughness_default")
    ao_def_u8 = scalar_to_u8(ao_default, "ao_default")

    loaded: Dict[str, Image8] = {}
    inputs: Dict[str, Tuple[Optional[Path], str, bool]] = {
        "metallic": (metallic, metallic_channel, False),
        "roughness": (
            smoothness if smoothness is not None else roughness,
            roughness_channel,
            smoothness is not None,
        ),
        "ao": (ao, ao_channel, False),
    }

    cache: Dict[Path, Image8] = {}
    for role, (fpath, _ch, _inv) in inputs.items():
        if fpath is not None:
            resolved = Path(fpath).resolve()
            if resolved not in cache:
                cache[resolved] = read_image(fpath, stdlib_only=stdlib_only)
            loaded[role] = cache[resolved]

    if loaded:
        dims = {role: (img.width, img.height) for role, img in loaded.items()}
        unique_dims = set(dims.values())
        if len(unique_dims) != 1:
            detail = ", ".join(
                f"{role}={w}x{h}" for role, (w, h) in sorted(dims.items())
            )
            raise ValueError(f"Mismatched input image dimensions: {detail}")
        width, height = next(iter(unique_dims))
        if size is not None and size != (width, height):
            raise ValueError(
                f"--size {size[0]}x{size[1]} does not match input image size {width}x{height}"
            )
    elif size is not None:
        width, height = size
    else:
        raise ValueError(
            "Provide at least one input map (--metallic, --roughness/--smoothness, --ao) "
            "or specify --size WIDTHxHEIGHT for a constant MRO texture."
        )

    num_pixels = width * height
    if "metallic" in loaded:
        r_plane = extract_channel(loaded["metallic"], metallic_channel, invert=False)
        r_src = f"{metallic} [{metallic_channel.upper()}]"
    else:
        r_plane = bytes([m_def_u8]) * num_pixels
        r_src = f"constant({metallic_default:.4f} -> {m_def_u8})"

    if "roughness" in loaded:
        is_smooth = smoothness is not None
        g_plane = extract_channel(loaded["roughness"], roughness_channel, invert=is_smooth)
        src_path = smoothness if is_smooth else roughness
        g_src = (
            f"1 - {src_path} [{roughness_channel.upper()}]"
            if is_smooth
            else f"{src_path} [{roughness_channel.upper()}]"
        )
    else:
        g_plane = bytes([r_def_u8]) * num_pixels
        g_src = f"constant({roughness_default:.4f} -> {r_def_u8})"

    if "ao" in loaded:
        b_plane = extract_channel(loaded["ao"], ao_channel, invert=False)
        b_src = f"{ao} [{ao_channel.upper()}]"
    else:
        b_plane = bytes([ao_def_u8]) * num_pixels
        b_src = f"constant({ao_default:.4f} -> {ao_def_u8})"

    rgb = bytearray(num_pixels * 3)
    rgb[0::3] = r_plane
    rgb[1::3] = g_plane
    rgb[2::3] = b_plane

    write_png_stdlib(
        output,
        width,
        height,
        bytes(rgb),
        color_type=COLOR_TYPE_RGB,
        filter_type=filter_type,
    )

    backends = sorted({img.backend for img in loaded.values()}) or ["stdlib"]
    return {
        "output": str(output),
        "width": width,
        "height": height,
        "format": "RGB8 (linear)",
        "channels": {
            "R_Metallic": r_src,
            "G_Roughness": g_src,
            "B_AO": b_src,
        },
        "backends_used": backends,
    }


def flip_normal_green(
    input_path: Path,
    output_path: Path,
    *,
    stdlib_only: bool = False,
    filter_type: int = 0,
) -> Dict[str, Any]:
    """Convert an OpenGL (+Y) normal map PNG to DirectX (-Y) by flipping `G = 255 - G`."""
    img = read_image(input_path, stdlib_only=stdlib_only)
    if img.source_channels < 3:
        raise ValueError(
            f"Normal map must be RGB or RGBA, got {img.source_channels}-channel grayscale image: {input_path}"
        )

    num_pixels = img.width * img.height
    rgba = img.rgba
    if img.has_alpha:
        out_buf = bytearray(rgba)
        out_buf[1::4] = rgba[1::4].translate(_INVERT_LUT)
        out_color_type = COLOR_TYPE_RGBA
        fmt = "RGBA8 (linear)"
    else:
        out_buf = bytearray(num_pixels * 3)
        out_buf[0::3] = rgba[0::4]
        out_buf[1::3] = rgba[1::4].translate(_INVERT_LUT)
        out_buf[2::3] = rgba[2::4]
        out_color_type = COLOR_TYPE_RGB
        fmt = "RGB8 (linear)"

    write_png_stdlib(
        output_path,
        img.width,
        img.height,
        bytes(out_buf),
        color_type=out_color_type,
        filter_type=filter_type,
    )
    return {
        "input": str(input_path),
        "output": str(output_path),
        "width": img.width,
        "height": img.height,
        "format": fmt,
        "operation": "G = 255 - G (OpenGL +Y -> DirectX -Y)",
        "backend_used": img.backend,
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Pack Unity Metallic/Roughness(or Smoothness)/AO maps into a UE5 linear 8-bit RGB MRO PNG "
            "and/or flip OpenGL (+Y) normal map green channels to DirectX (-Y)."
        )
    )
    parser.add_argument("--metallic", type=Path, default=None, help="Path to Metallic PNG map.")
    rough_group = parser.add_mutually_exclusive_group()
    rough_group.add_argument(
        "--roughness", type=Path, default=None, help="Path to Roughness PNG map."
    )
    rough_group.add_argument(
        "--smoothness",
        type=Path,
        default=None,
        help="Path to Unity Smoothness PNG map (inverted as Roughness = 1 - Smoothness).",
    )
    parser.add_argument("--ao", type=Path, default=None, help="Path to Ambient Occlusion PNG map.")

    parser.add_argument(
        "--metallic-channel",
        type=str.lower,
        default="r",
        choices=VALID_CHANNELS,
        help="Source channel to sample from --metallic (default: r).",
    )
    parser.add_argument(
        "--roughness-channel",
        "--smoothness-channel",
        dest="roughness_channel",
        type=str.lower,
        default="r",
        choices=VALID_CHANNELS,
        help="Source channel to sample from --roughness or --smoothness (default: r; use 'a' for Unity _MetallicGlossMap).",
    )
    parser.add_argument(
        "--ao-channel",
        type=str.lower,
        default="r",
        choices=VALID_CHANNELS,
        help="Source channel to sample from --ao (default: r).",
    )

    parser.add_argument(
        "--metallic-default",
        type=float,
        default=0.0,
        help="Scalar fallback for Metallic [0.0..1.0] when --metallic is omitted (default: 0.0).",
    )
    parser.add_argument(
        "--roughness-default",
        type=float,
        default=0.5,
        help="Scalar fallback for Roughness [0.0..1.0] when --roughness/--smoothness is omitted (default: 0.5).",
    )
    parser.add_argument(
        "--ao-default",
        type=float,
        default=1.0,
        help="Scalar fallback for AO [0.0..1.0] when --ao is omitted (default: 1.0).",
    )
    parser.add_argument(
        "--size",
        default=None,
        help="Explicit WIDTHxHEIGHT (e.g. 64x64) for constant MRO packing when no input maps are given.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output path for packed linear 8-bit RGB MRO PNG.",
    )

    parser.add_argument(
        "--flip-normal-y",
        type=Path,
        default=None,
        help="Input Unity OpenGL (+Y) normal map PNG to convert to UE5 DirectX (-Y) via G = 255 - G.",
    )
    parser.add_argument(
        "--normal-output",
        type=Path,
        default=None,
        help="Output path for the green-channel-flipped DirectX normal map PNG.",
    )

    parser.add_argument(
        "--stdlib-only",
        action="store_true",
        help="Force the pure-Python stdlib PNG reader/writer and disable optional Pillow fallback.",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Emit machine-readable JSON summary to stdout.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    has_mro_inputs = any(
        x is not None for x in (args.metallic, args.roughness, args.smoothness, args.ao, args.size)
    )
    want_mro = (
        has_mro_inputs
        or (args.output is not None and args.normal_output is not None)
        or (args.output is not None and args.flip_normal_y is None)
    )
    want_normal = args.flip_normal_y is not None

    if not want_mro and not want_normal:
        print(
            "Error: specify MRO inputs (--metallic/--roughness/--smoothness/--ao or --size) with --output, "
            "and/or --flip-normal-y with --normal-output.",
            file=sys.stderr,
        )
        return 2

    if want_mro and args.output is None:
        print("Error: --output is required when packing an MRO texture.", file=sys.stderr)
        return 2

    normal_out = args.normal_output
    if want_normal and normal_out is None:
        if not want_mro and args.output is not None:
            normal_out = args.output
        else:
            print(
                "Error: --normal-output is required when using --flip-normal-y.",
                file=sys.stderr,
            )
            return 2

    summary: Dict[str, Any] = {}
    try:
        if want_mro:
            parsed_size = parse_size(args.size) if args.size is not None else None
            summary["mro"] = pack_mro(
                output=args.output,
                metallic=args.metallic,
                roughness=args.roughness,
                smoothness=args.smoothness,
                ao=args.ao,
                metallic_channel=args.metallic_channel,
                roughness_channel=args.roughness_channel,
                ao_channel=args.ao_channel,
                metallic_default=args.metallic_default,
                roughness_default=args.roughness_default,
                ao_default=args.ao_default,
                size=parsed_size,
                stdlib_only=args.stdlib_only,
            )

        if want_normal:
            assert normal_out is not None
            summary["normal_flip"] = flip_normal_green(
                args.flip_normal_y,
                normal_out,
                stdlib_only=args.stdlib_only,
            )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.emit_json:
        print(json.dumps(summary, indent=2))
    else:
        if "mro" in summary:
            m = summary["mro"]
            print(
                f"Packed MRO ({m['width']}x{m['height']} {m['format']}): {m['output']}\n"
                f"  R (Metallic) : {m['channels']['R_Metallic']}\n"
                f"  G (Roughness): {m['channels']['G_Roughness']}\n"
                f"  B (AO)       : {m['channels']['B_AO']}"
            )
        if "normal_flip" in summary:
            n = summary["normal_flip"]
            print(
                f"Flipped Normal Y ({n['width']}x{n['height']} {n['format']}): "
                f"{n['input']} -> {n['output']} ({n['operation']})"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
