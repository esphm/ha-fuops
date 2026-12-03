"""Render brand-src/*.svg to the PNG sizes Home Assistant expects in brand/.

Icons: 256x256 and 512x512 (@2x). Logos: 256 px and 512 px (@2x) high.
Every image is trimmed to its content first, as the brand rules ask.
"""

from io import BytesIO
from pathlib import Path

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "brand-src"
OUT = ROOT / "custom_components" / "fuops" / "brand"


def render(svg: Path, height: int) -> Image.Image:
    png = cairosvg.svg2png(url=str(svg), output_height=height * 4)
    image = Image.open(BytesIO(png)).convert("RGBA")
    image = image.crop(image.getbbox())
    if svg.stem.endswith("icon"):
        side = max(image.size)
        square = Image.new("RGBA", (side, side))
        square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
        return square.resize((height, height), Image.Resampling.LANCZOS)
    width = round(image.width * height / image.height)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for svg in sorted(SRC.glob("*.svg")):
        for suffix, height in (("", 256), ("@2x", 512)):
            target = OUT / f"{svg.stem}{suffix}.png"
            render(svg, height).save(target, optimize=True)
            print(target.relative_to(ROOT), Image.open(target).size)


if __name__ == "__main__":
    main()
