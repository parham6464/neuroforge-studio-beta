"""Generate NeuroForge Studio app icon (PNG + multi-size ICO) using Pillow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "packaging" / "resources"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def make_icon(size: int = 1024) -> Image.Image:
    scale = size / 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=14 * scale, fill="#101820")
    # Stylised N mark in warm paper white.
    cream = "#f3efe4"
    draw.polygon([(16 * scale, 46 * scale), (16 * scale, 18 * scale), (22 * scale, 18 * scale), (36 * scale, 36 * scale), (36 * scale, 18 * scale), (42 * scale, 18 * scale), (42 * scale, 46 * scale), (36 * scale, 46 * scale), (22 * scale, 28 * scale), (22 * scale, 46 * scale)], fill=cream)
    # Amber node.
    cx, cy, r = 46 * scale, 20 * scale, 7.5 * scale
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#d98b2b")
    stroke = max(2, int(2.2 * scale))
    draw.line([(cx - 3.6 * scale, cy), (cx + 3.6 * scale, cy)], fill="#101820", width=stroke)
    draw.line([(cx, cy - 3.6 * scale), (cx, cy + 3.6 * scale)], fill="#101820", width=stroke)
    # Teal base line.
    draw.line([(16 * scale, 53 * scale), (48 * scale, 53 * scale)], fill="#2f8f83", width=max(2, int(3 * scale)))
    return img.resize((256, 256), Image.LANCZOS)


def main() -> None:
    icon = make_icon()
    png_path = OUT_DIR / "icon.png"
    ico_path = OUT_DIR / "icon.ico"
    icon.save(png_path)
    icon.save(ico_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"Wrote {png_path} and {ico_path}")


if __name__ == "__main__":
    main()
