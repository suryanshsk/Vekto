from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "desktop_app" / "assets"
SIZE = 1024


def make_icon() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (17, 24, 39, 255))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((56, 56, 968, 968), radius=245, fill=(31, 41, 74, 255))
    draw.rounded_rectangle((112, 112, 912, 912), radius=210, fill=(39, 52, 94, 255))

    draw.ellipse((246, 220, 778, 752), fill=(109, 91, 255, 255))
    draw.polygon(
        [(464, 355), (666, 530), (535, 551), (617, 691), (550, 727), (470, 582), (382, 680)],
        fill=(255, 255, 255, 255),
    )
    draw.rounded_rectangle((216, 808, 808, 856), radius=24, fill=(83, 219, 201, 255))
    return image


def main() -> None:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    icon = make_icon()
    icon.save(ASSET_DIR / "vekto.png")
    icon.save(
        ASSET_DIR / "vekto.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    if sys.platform == "darwin":
        iconset = ASSET_DIR / "vekto.iconset"
        iconset.mkdir(exist_ok=True)
        for size in (16, 32, 128, 256, 512):
            icon.resize((size, size), Image.Resampling.LANCZOS).save(
                iconset / f"icon_{size}x{size}.png"
            )
        for size in (32, 64, 256, 512, 1024):
            points = size // 2
            icon.resize((size, size), Image.Resampling.LANCZOS).save(
                iconset / f"icon_{points}x{points}@2x.png"
            )
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(ASSET_DIR / "vekto.icns")],
            check=True,
        )


if __name__ == "__main__":
    main()
