"""Скачивание и подготовка картинок для Telegram."""
from __future__ import annotations

import io

import httpx
from PIL import Image, ImageOps

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class MediaError(RuntimeError):
    """Не удалось скачать или обработать картинку."""


class MediaProcessor:
    def __init__(
        self,
        client: httpx.Client | None = None,
        max_width: int = 1280,
        quality: int = 85,
    ) -> None:
        self.client = client or httpx.Client(
            timeout=20.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )
        self.max_width = max_width
        self.quality = quality

    def download(self, url: str) -> bytes:
        try:
            response = self.client.get(url)
        except httpx.HTTPError as exc:
            raise MediaError(f"network error: {exc}") from exc
        if response.status_code != 200:
            raise MediaError(f"HTTP {response.status_code} for {url}")

        content_type = response.headers.get("content-type", "")
        if content_type and not content_type.startswith("image/"):
            raise MediaError(f"not an image: {content_type}")
        return response.content

    def prepare(self, url: str) -> bytes:
        return self.resize(self.download(url))

    def resize(self, raw: bytes) -> bytes:
        try:
            image = Image.open(io.BytesIO(raw))
        except Exception as exc:  # noqa: BLE001
            raise MediaError(f"cannot open image: {exc}") from exc

        image = ImageOps.exif_transpose(image)
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")

        if image.width > self.max_width:
            ratio = self.max_width / image.width
            image = image.resize(
                (self.max_width, int(image.height * ratio)),
                Image.Resampling.LANCZOS,
            )

        output = io.BytesIO()
        image.save(
            output,
            format="JPEG",
            quality=self.quality,
            optimize=True,
        )
        data = output.getvalue()
        if not data:
            raise MediaError("empty image after processing")
        return data
