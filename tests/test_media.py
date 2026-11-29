"""Тесты обработки картинок."""
import io

from PIL import Image

from core.media import MediaProcessor


def make_png(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), "red")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_resize_downscales_to_max_width():
    processor = MediaProcessor(max_width=1280)
    result = processor.resize(make_png(2000, 1000))
    image = Image.open(io.BytesIO(result))
    assert image.width == 1280
    assert image.format == "JPEG"


def test_resize_keeps_small_image_size():
    processor = MediaProcessor(max_width=1280)
    result = processor.resize(make_png(800, 400))
    image = Image.open(io.BytesIO(result))
    assert image.width == 800
    assert image.format == "JPEG"
