"""Создаёт нейтральную заглушку assets/placeholder.jpg."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "placeholder.jpg"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1280, 720), (24, 26, 32))
    draw = ImageDraw.Draw(image)

    font_path = "C:/Windows/Fonts/arialbd.ttf"
    try:
        font = ImageFont.truetype(font_path, 72)
    except OSError:
        font = ImageFont.load_default()

    text = "Игровые новости"
    bbox = draw.textbbox((0, 0), text, font=font)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    draw.text(
        ((1280 - width) / 2, (720 - height) / 2 - 20),
        text,
        fill=(235, 235, 235),
        font=font,
    )
    draw.rectangle([(440, 470), (840, 474)], fill=(90, 160, 255))
    image.save(OUT, format="JPEG", quality=90)
    print(OUT)


if __name__ == "__main__":
    main()
