"""Разрешение картинки для новости без внешних регистраций.

Цепочка приоритетов:
1. Картинка из RSS (media/enclosure).
2. og:image / twitter:image со страницы статьи.
3. Обложка игры через публичный Steam API.
4. Картинка страницы через Wikipedia API.
5. None — вызывающий код подставляет заглушку.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

STEAM_SEARCH = "https://store.steampowered.com/api/storesearch/"
STEAM_APP = "https://store.steampowered.com/api/appdetails"
WIKI_API = "https://{lang}.wikipedia.org/w/api.php"


class ImageResult(BaseModel):
    url: str
    source: str  # rss | og | steam | wikipedia
    attribution: str | None = None


class ImageResolver:
    """Ищет картинку для новости, не требуя API-ключей."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        timeout: float = 12.0,
    ) -> None:
        self.client = client or httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )

    def resolve(
        self,
        article_url: str,
        title: str,
        rss_image_url: str | None = None,
        game_name: str | None = None,
    ) -> ImageResult | None:
        # Сначала og:image: это обычно hero-картинка статьи в высоком разрешении.
        og = self._og_image(article_url)
        if og:
            return ImageResult(url=og, source="og", attribution=article_url)

        if rss_image_url:
            return ImageResult(
                url=self._upgrade_rss_image(rss_image_url),
                source="rss",
            )

        query = game_name or title
        steam = self._steam_image(query)
        if steam:
            return ImageResult(url=steam, source="steam", attribution="Steam")

        wiki = self._wikipedia_image(query)
        if wiki:
            return ImageResult(
                url=wiki, source="wikipedia", attribution="Wikipedia"
            )

        return None

    @staticmethod
    def _upgrade_rss_image(url: str) -> str:
        """Просим у GNM картинку шириной 1200 вместо 690."""
        if "assetsio.gnwcdn.com" in url and "width=690" in url:
            return url.replace("width=690", "width=1200")
        return url

    def _og_image(self, article_url: str) -> str | None:
        try:
            resp = self.client.get(article_url)
        except httpx.HTTPError:
            return None
        if resp.status_code != 200:
            return None

        soup = BeautifulSoup(resp.text, "html.parser")
        for attrs in (
            {"property": "og:image"},
            {"name": "twitter:image"},
            {"property": "twitter:image"},
        ):
            tag = soup.find("meta", attrs=attrs)
            if tag and tag.get("content"):
                return urljoin(article_url, str(tag["content"]).strip())
        return None

    def _steam_image(self, query: str) -> str | None:
        try:
            resp = self.client.get(
                STEAM_SEARCH,
                params={"term": query, "cc": "us", "l": "en"},
            )
        except httpx.HTTPError:
            return None
        if resp.status_code != 200:
            return None
        try:
            items = resp.json().get("items", [])
        except ValueError:
            return None

        appid = self._best_steam_match(query, items)
        if not appid:
            return None

        try:
            resp = self.client.get(
                STEAM_APP,
                params={"appids": appid, "cc": "us", "l": "en"},
            )
        except httpx.HTTPError:
            return None
        if resp.status_code != 200:
            return None
        try:
            payload = resp.json().get(str(appid), {})
        except ValueError:
            return None

        data = payload.get("data") or {}
        for key in ("header_image", "capsule_image", "background_raw"):
            if data.get(key):
                return data[key]
        screenshots = data.get("screenshots") or []
        if screenshots:
            return screenshots[0].get("path_full")
        return None

    @staticmethod
    def _best_steam_match(query: str, items: list[dict]) -> int | None:
        """Выбирает наиболее похожее название, чтобы не взять DLC или саундтрек."""
        best_id: int | None = None
        best_score = 0.0
        needle = query.lower().strip()

        for item in items:
            name = str(item.get("name", "")).lower().strip()
            if not name:
                continue
            score = SequenceMatcher(None, needle, name).ratio()
            if needle in name or name in needle:
                score += 0.2
            if score > best_score:
                best_score = score
                best_id = item.get("id")

        return best_id if best_score >= 0.45 else None

    def _wikipedia_image(self, query: str) -> str | None:
        for lang in ("en", "ru"):
            try:
                resp = self.client.get(
                    WIKI_API.format(lang=lang),
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": query,
                        "gsrlimit": 1,
                        "prop": "pageimages",
                        "pithumbsize": 1000,
                        "format": "json",
                    },
                )
            except httpx.HTTPError:
                continue
            if resp.status_code != 200:
                continue
            try:
                pages = resp.json().get("query", {}).get("pages", {})
            except ValueError:
                continue

            for page in pages.values():
                thumb = page.get("thumbnail", {}).get("source")
                if thumb:
                    return thumb
        return None
