"""Generate the Android launcher icons from icon.svg. Standard library only:

    python3 tools/make_icons.py          # write launcher_icons/*.png
    python3 tools/make_icons.py --check  # fail if the committed files differ

icon.svg stays the one drawing of the icon. This reads its shapes and renders
the four files the launcher_icons/* keys in export_presets.cfg point at, so a
colour changed there reaches the headset after `just icons`.

- main: icon.svg as drawn, rounded corners included.
- adaptive_background: the background colour alone, edge to edge. The launcher
  applies its own mask, so this layer has no corners of its own.
- adaptive_foreground: the paddle and ball, the same size against the visible
  area as in icon.svg, and inside the circle no launcher mask may clip.
- adaptive_monochrome: the same silhouette in white, for launchers that tint
  icons to a theme. Only its alpha matters.

launcher_icons/ carries a .gdignore. The exporter reads the PNGs straight from
disk, and without it Godot would also import them as textures and pack copies
into the game.
"""

import argparse
import math
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "icon.svg"
OUTPUT = ROOT / "launcher_icons"

MAIN = 192
# An adaptive layer is 108 dp. A launcher shows about the middle 72 dp, and no
# mask may clip the middle 66 dp.
LAYER = 432
VISIBLE = LAYER * 72 / 108
SAFE_RADIUS = LAYER * 66 / 108 / 2

# Centre of the smallest circle around the paddle and ball, in icon.svg units.
# icon.svg places them a little to the left, which a round mask would show.
# tools/test_make_icons.py fails if the drawing outgrows the safe zone.
ART_CENTER = (67.7, 63.8)

# Scanlines per pixel row. Horizontal coverage is exact, so this only sets how
# smooth near-horizontal edges are.
ROWS = 16


def read_shapes(path=SOURCE):
    """(cx, cy, half width, half height, corner rx, corner ry, rgb) per shape.

    A circle or an ellipse is a rounded box whose corners meet, so one form
    covers everything icon.svg uses. Anything else is refused, not skipped.
    """
    shapes = []
    for node in ET.parse(path).getroot():
        tag = node.tag.rpartition("}")[2]
        if tag not in ("rect", "ellipse", "circle"):
            raise ValueError(f"{path.name}: <{tag}> is not supported")
        at = {k: float(v) for k, v in node.attrib.items() if k != "fill"}
        if tag == "rect":
            w, h, r = at["width"] / 2, at["height"] / 2, at.get("rx", 0.0)
            box = (at.get("x", 0.0) + w, at.get("y", 0.0) + h, w, h, r, r)
        elif tag == "ellipse":
            box = (at["cx"], at["cy"], at["rx"], at["ry"], at["rx"], at["ry"])
        else:
            box = (at["cx"], at["cy"], at["r"], at["r"], at["r"], at["r"])
        fill = node.attrib["fill"]
        rgb = tuple(int(fill[i : i + 2], 16) for i in (1, 3, 5))
        shapes.append((*box, rgb))
    return shapes


def half_span(shape, y):
    """Half the shape's width at height y, or None above and below it."""
    _, cy, w, h, rx, ry, _ = shape
    dy = abs(y - cy)
    if dy >= h:
        return None
    into_corner = dy - (h - ry)
    if into_corner <= 0:
        return w
    return w - rx + rx * math.sqrt(1 - (into_corner / ry) ** 2)


def coverage(shape, size, scale, center):
    """Yield (pixel index, fraction covered) with `center` mid-image."""
    for row in range(size):
        line = [0.0] * size
        for sub in range(ROWS):
            y = (row + (sub + 0.5) / ROWS - size / 2) / scale + center[1]
            half = half_span(shape, y)
            if half is None:
                continue
            left = max(0.0, (shape[0] - half - center[0]) * scale + size / 2)
            right = min(size, (shape[0] + half - center[0]) * scale + size / 2)
            for x in range(int(left), math.ceil(right)):
                line[x] += min(right, x + 1) - max(left, x)
        for x, total in enumerate(line):
            if total > 0:
                yield row * size + x, min(1.0, total / ROWS)


def render(shapes, size, scale, center, color=None):
    """Paint the shapes in order. RGBA bytes, straight alpha."""
    pixels = [(0.0, 0.0, 0.0, 0.0)] * (size * size)  # premultiplied
    for shape in shapes:
        rgb = color or shape[-1]
        for i, a in coverage(shape, size, scale, center):
            r, g, b, under = pixels[i]
            keep = 1 - a
            pixels[i] = (
                rgb[0] * a + r * keep,
                rgb[1] * a + g * keep,
                rgb[2] * a + b * keep,
                a + under * keep,
            )
    out = bytearray()
    for r, g, b, a in pixels:
        alpha = round(a * 255)
        if alpha:
            out += bytes((round(r / a), round(g / a), round(b / a), alpha))
        else:
            out += bytes(4)
    return bytes(out)


def render_all():
    """File stem: (size, RGBA bytes)."""
    background, *art = read_shapes()
    fit = VISIBLE / (2 * background[2])
    middle = background[:2]
    return {
        "main_192x192": (
            MAIN,
            render([background, *art], MAIN, MAIN / (2 * background[2]), middle),
        ),
        "adaptive_foreground_432x432": (LAYER, render(art, LAYER, fit, ART_CENTER)),
        "adaptive_background_432x432": (
            LAYER,
            bytes((*background[-1], 255)) * (LAYER * LAYER),
        ),
        "adaptive_monochrome_432x432": (
            LAYER,
            render(art, LAYER, fit, ART_CENTER, color=(255, 255, 255)),
        ),
    }


def encode(size, rgba):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    stride = size * 4
    rows = b"".join(b"\0" + rgba[i : i + stride] for i in range(0, len(rgba), stride))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def decode(png):
    """(size, RGBA bytes) of a file encode() wrote.

    --check compares pixels, not files: zlib builds may compress the same
    pixels to different bytes.
    """
    size = struct.unpack(">I", png[16:20])[0]
    length = struct.unpack(">I", png[33:37])[0]
    rows = zlib.decompress(png[41 : 41 + length])
    stride = size * 4 + 1
    return size, b"".join(rows[i + 1 : i + stride] for i in range(0, len(rows), stride))


def matches(path, size, rgba):
    try:
        return decode(path.read_bytes()) == (size, rgba)
    except (OSError, struct.error, zlib.error):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare against launcher_icons/ instead of writing",
    )
    args = parser.parse_args()

    stale = []
    for name, (size, rgba) in render_all().items():
        path = OUTPUT / f"{name}.png"
        if args.check:
            if not matches(path, size, rgba):
                stale.append(path.name)
        else:
            data = encode(size, rgba)
            path.write_bytes(data)
            print(f"wrote {path.relative_to(ROOT)} ({len(data)} bytes)")

    if stale:
        print(f"out of date with icon.svg: {', '.join(stale)}")
        print("run `just icons` and commit the result")
        return 1
    if args.check:
        print("launcher_icons/ matches icon.svg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
