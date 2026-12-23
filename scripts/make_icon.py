"""Draw the app icon (a wrapped present) and write it as assets/icon.ico.

PyInstaller needs a .ico for the Windows executable. This script draws it from
simple shapes with no third-party library (no Pillow): each pixel is sampled a
few times for smooth edges, every size is PNG-encoded, and the PNGs are packed
into one .ico. Run it again only to change the icon:

    python scripts/make_icon.py
"""

import struct
import zlib
from collections.abc import Callable
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)
SAMPLES = 3  # per axis: 9 samples per pixel
OUTPUT = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"

RGBA = tuple[int, int, int, int]
Shape = tuple[Callable[[float, float], bool], RGBA]


def _hex(colour: str) -> RGBA:
    return (int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16), 255)


def _rect(x1: float, y1: float, x2: float, y2: float) -> Callable[[float, float], bool]:
    return lambda x, y: x1 <= x <= x2 and y1 <= y <= y2


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> Callable[[float, float], bool]:
    return lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1


def _ring(
    cx: float, cy: float, rx: float, ry: float, inner: float
) -> Callable[[float, float], bool]:
    outer = _ellipse(cx, cy, rx, ry)
    hole = _ellipse(cx, cy, rx * inner, ry * inner)
    return lambda x, y: outer(x, y) and not hole(x, y)


RED, RED_DEEP = _hex("#C8323A"), _hex("#8E2430")
GOLD, GOLD_LIGHT = _hex("#F4C95D"), _hex("#F7D57E")

# Painted in order: later shapes cover earlier ones. Coordinates are 0..1.
SHAPES: list[Shape] = [
    (_rect(0.12, 0.42, 0.88, 0.94), RED),  # the box
    (_rect(0.06, 0.30, 0.94, 0.45), RED_DEEP),  # the lid
    (_rect(0.43, 0.30, 0.57, 0.94), GOLD),  # vertical ribbon
    (_rect(0.12, 0.62, 0.88, 0.72), GOLD),  # horizontal ribbon
    (_ring(0.34, 0.20, 0.17, 0.12, 0.45), GOLD),  # bow, left loop
    (_ring(0.66, 0.20, 0.17, 0.12, 0.45), GOLD),  # bow, right loop
    (_ellipse(0.50, 0.27, 0.075, 0.065), GOLD_LIGHT),  # knot
]


def _pixel(px: int, py: int, size: int) -> RGBA:
    """Average the samples of one pixel (premultiplied, so edges blend cleanly)."""
    red = green = blue = alpha = 0
    for sy in range(SAMPLES):
        for sx in range(SAMPLES):
            x = (px + (sx + 0.5) / SAMPLES) / size
            y = (py + (sy + 0.5) / SAMPLES) / size
            colour = next((c for inside, c in reversed(SHAPES) if inside(x, y)), None)
            if colour is not None:
                red, green, blue, alpha = (
                    red + colour[0],
                    green + colour[1],
                    blue + colour[2],
                    alpha + 255,
                )
    count = SAMPLES * SAMPLES
    if alpha == 0:
        return (0, 0, 0, 0)
    covered = alpha // 255
    return (red // covered, green // covered, blue // covered, alpha // count)


def _png(size: int) -> bytes:
    rows = bytearray()
    for py in range(size):
        rows.append(0)  # no filter
        for px in range(size):
            rows += bytes(_pixel(px, py, size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


def build_ico() -> bytes:
    """An .ico holding one PNG image per size."""
    images = [_png(size) for size in SIZES]
    directory = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for size, image in zip(SIZES, images, strict=True):
        side = 0 if size == 256 else size  # 0 means 256 in an icon directory
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    return directory + entries + b"".join(images)


if __name__ == "__main__":
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_bytes(build_ico())
    print(
        f"Wrote {OUTPUT} ({OUTPUT.stat().st_size // 1024} KB, sizes {', '.join(map(str, SIZES))})"
    )
