"""Fail unless an APK carries the four icons in launcher_icons/. Needs Pillow.

    python3 tools/check_apk_icons.py build/paddleball-release.apk

Godot falls back to config/icon without failing the export when it cannot load
a launcher icon, so only the APK shows whether they arrived. The exporter
picks the file names and the image format, so this matches on pixels: for each
icon, some image of the same size in the APK has to look like it.
"""

import io
import sys
import zipfile

from PIL import Image, ImageChops, ImageStat

import make_icons
from release_channel import ICON_KEYS

# Mean difference per channel, out of 255. Leaves room for lossy compression;
# a different icon is several times this.
TOLERANCE = 2.0


def premultiplied(image):
    # Colour under a transparent pixel is noise, and encoders discard it.
    return image.convert("RGBA").convert("RGBa")


def difference(a, b):
    return max(ImageStat.Stat(ImageChops.difference(a, b)).mean)


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: check_apk_icons.py APK")

    packed = []
    with zipfile.ZipFile(sys.argv[1]) as apk:
        for name in apk.namelist():
            if name.startswith("res/") and name.endswith((".png", ".webp")):
                if name.endswith(".9.png"):
                    continue
                image = Image.open(io.BytesIO(apk.read(name)))
                packed.append((name, premultiplied(image)))

    missing = 0
    for key in ICON_KEYS:
        path = make_icons.OUTPUT / (key.rsplit("/", 1)[-1] + ".png")
        if not path.is_file():
            print(f"::error::missing launcher icon reference: {path}")
            missing += 1
            continue
        wanted = premultiplied(Image.open(path))
        same_size = [(n, i) for n, i in packed if i.size == wanted.size]
        scores = [(difference(wanted, i), n) for n, i in same_size]
        best, name = min(scores, default=(None, None))
        if best is not None and best <= TOLERANCE:
            print(f"{path.name}: {name} (mean difference {best:.2f})")
        else:
            missing += 1
            print(f"::error::{path.name} is not in the APK; closest: {name} ({best})")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
