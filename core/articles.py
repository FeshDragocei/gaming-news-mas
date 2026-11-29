"""Извлечение текста статьи."""
from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class ArticleFetchError(RuntimeError):
    """Не удалось получить текст статьи."""


def fetch_article_text(
    url: str,
    max_chars: int = 12000,
    client: httpx.Client | None = None,
) -> str:
    """Скачать статью и вытащить абзацы без навигации и рекламы."""
    own_client = client is None
    active = client or httpx.Client(
        timeout=20.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    )
    try:
        try:
            response = active.get(url)
        except httpx.HTTPError as exc:
            raise ArticleFetchError(f"network error: {exc}") from exc
    finally:
        if own_client:
            active.close()

    if response.status_code != 200:
        raise ArticleFetchError(f"HTTP {response.status_code} for {url}")

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()

    container = soup.find("article") or soup.find("main") or soup.body
    if container is None:
        return ""

    paragraphs: list[str] = []
    for paragraph in container.find_all("p"):
        text = " ".join(paragraph.get_text(" ", strip=True).split())
        if len(text) >= 40:
            paragraphs.append(text)

    return "\n\n".join(paragraphs)[:max_chars]
