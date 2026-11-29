"""Сбор кандидатов из RSS."""
from __future__ import annotations

import hashlib
from pathlib import Path

import feedparser
import httpx
import yaml

from harness.curator_schema import Candidate

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def load_sources(path: Path) -> list[dict]:
    """Прочитать config/sources.yaml."""
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)["sources"]


def _candidate_id(url: str) -> str:
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:12]


def _image_from_entry(entry) -> str | None:
    """Достать картинку из RSS: media:content, media:thumbnail или enclosure."""
    for key in ("media_content", "media_thumbnail"):
        for item in entry.get(key, []) or []:
            if item.get("url"):
                return item["url"]
    for enclosure in entry.get("enclosures", []) or []:
        href = enclosure.get("href")
        if href and str(enclosure.get("type", "")).startswith("image/"):
            return href
    return None


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def fetch_candidates(
    sources: list[dict],
    per_feed: int = 5,
    limit: int = 60,
    client: httpx.Client | None = None,
) -> list[Candidate]:
    """Собрать кандидатов из включённых RSS-лент."""
    own_client = client is None
    active = client or httpx.Client(
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    )
    candidates: list[Candidate] = []
    seen: set[str] = set()

    try:
        for source in sources:
            if not source.get("enabled", True):
                continue
            try:
                response = active.get(source["url"])
            except httpx.HTTPError:
                continue
            if response.status_code != 200:
                continue

            feed = feedparser.parse(response.text)
            for entry in feed.entries[:per_feed]:
                url = entry.get("link")
                title = _clean(entry.get("title", ""))
                if not url or not title or url in seen:
                    continue
                seen.add(url)
                candidates.append(
                    Candidate(
                        id=_candidate_id(url),
                        title=title,
                        source=source.get("name", ""),
                        url=url,
                        published_at=entry.get("published", "")
                        or entry.get("updated", ""),
                        snippet=_clean(entry.get("summary", ""))[:300],
                        image_url=_image_from_entry(entry),
                    )
                )
                if len(candidates) >= limit:
                    return candidates
    finally:
        if own_client:
            active.close()

    return candidates
