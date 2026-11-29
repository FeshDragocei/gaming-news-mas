"""Живой прогон Curator на реальных RSS-лентах."""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import feedparser
import httpx
import yaml
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.curator import run_curator  # noqa: E402
from harness.curator_schema import Candidate  # noqa: E402

load_dotenv(ROOT / ".env")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def load_sources() -> list[dict]:
    with open(ROOT / "config" / "sources.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)["sources"]


def make_id(url: str) -> str:
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:10]


def clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def extract_image(entry) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for item in entry.get(key, []) or []:
            url = item.get("url")
            if url:
                return url
    for enc in entry.get("enclosures", []) or []:
        href = enc.get("href")
        if href and str(enc.get("type", "")).startswith("image/"):
            return href
    return None


def fetch_candidates(sources: list[dict], per_feed: int = 5, max_total: int = 60) -> list[Candidate]:
    candidates: list[Candidate] = []
    seen: set[str] = set()

    with httpx.Client(
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for src in sources:
            if not src.get("enabled", True):
                continue
            try:
                response = client.get(src["url"])
                response.raise_for_status()
                feed = feedparser.parse(response.text)
            except Exception as exc:  # noqa: BLE001
                print(f"[WARN] {src['name']}: {exc}")
                continue

            for entry in feed.entries[:per_feed]:
                url = entry.get("link", "")
                if not url or url in seen:
                    continue
                seen.add(url)
                candidates.append(
                    Candidate(
                        id=make_id(url),
                        title=clean_html(entry.get("title", "")),
                        source=src["name"],
                        url=url,
                        published_at=entry.get("published", "") or entry.get("updated", ""),
                        snippet=clean_html(entry.get("summary", ""))[:300],
                        image_url=extract_image(entry),
                    )
                )
                if len(candidates) >= max_total:
                    return candidates

    return candidates


def main() -> None:
    sources = load_sources()
    candidates = fetch_candidates(sources)
    print(f"Собрано кандидатов: {len(candidates)}")
    if not candidates:
        print("Нет кандидатов — проверь RSS.")
        return

    output = run_curator(candidates, max_posts=10)
    by_id = {c.id: c for c in candidates}

    print("\n=== ВЫБРАНО ===")
    for story in output.selected:
        candidate = by_id[story.candidate_id]
        print(f"{story.rank}. [{story.category}/{story.status}] {candidate.title}")
        print(f"   {candidate.source} — {candidate.url}")
        print(f"   Картинка: {'да' if candidate.image_url else 'нет'}")
        print(f"   Почему: {story.reason}\n")

    print("=== БЭКЛОГ ===")
    for candidate_id in output.backlog:
        candidate = by_id.get(candidate_id)
        if candidate:
            print(f"- {candidate.title} ({candidate.source})")


if __name__ == "__main__":
    main()
