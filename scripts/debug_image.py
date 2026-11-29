"""Диагностика картинки последнего поста."""
import io
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.queue import ModerationQueue

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def describe(label: str, url: str) -> None:
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": UA},
            follow_redirects=True,
            timeout=20.0,
        )
        print(
            f"{label}: status={response.status_code} "
            f"type={response.headers.get('content-type')} "
            f"bytes={len(response.content)}"
        )
        image = Image.open(io.BytesIO(response.content))
        print(f"  size={image.size} format={image.format}")
    except Exception as exc:  # noqa: BLE001
        print(f"{label}: ERROR {exc}")


def main() -> None:
    queue = ModerationQueue(Path("state/moderation_queue.json"))
    item = queue.list()[0]
    print("item:", item.candidate.id)
    print("title:", item.candidate.title)
    print("candidate image:", item.candidate.image_url)
    print("resolved image:", item.image)

    url = item.image.url if item.image else item.candidate.image_url
    if url:
        describe("rss/first", url)
        if "width=690" in url:
            describe("rss/1200", url.replace("width=690", "width=1200"))

    try:
        response = httpx.get(
            item.candidate.url,
            headers={"User-Agent": UA},
            follow_redirects=True,
            timeout=20.0,
        )
        soup = BeautifulSoup(response.text, "html.parser")
        tag = soup.find("meta", attrs={"property": "og:image"})
        og_url = tag.get("content") if tag else None
        print("og:image:", og_url)
        if og_url:
            describe("og", og_url)
    except Exception as exc:  # noqa: BLE001
        print("article ERROR:", exc)


if __name__ == "__main__":
    main()
