"""Живой прогон Writer на реальной новости."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core.articles import ArticleFetchError, fetch_article_text  # noqa: E402
from core.rss import fetch_candidates, load_sources  # noqa: E402
from harness.curator import run_curator  # noqa: E402
from harness.writer import run_writer  # noqa: E402
from harness.writer_schema import WriterInput  # noqa: E402


def main() -> None:
    sources = load_sources(ROOT / "config" / "sources.yaml")
    candidates = fetch_candidates(sources, per_feed=5, limit=60)
    print(f"Кандидатов: {len(candidates)}")

    curated = run_curator(candidates)
    if not curated.selected:
        print("Curator ничего не выбрал.")
        return

    by_id = {candidate.id: candidate for candidate in candidates}
    for story in curated.selected:
        candidate = by_id[story.candidate_id]
        try:
            article_text = fetch_article_text(candidate.url)
        except ArticleFetchError as exc:
            print(f"Пропуск {candidate.source}: {exc}")
            continue
        if len(article_text) < 200:
            print(f"Пропуск {candidate.source}: мало текста ({len(article_text)})")
            continue

        print(f"\nИсточник: {candidate.source}")
        print(f"Статья: {candidate.url}")
        print(f"Текст статьи: {len(article_text)} символов")

        payload = WriterInput(
            title=candidate.title,
            source=candidate.source,
            url=candidate.url,
            category=story.category,
            reason=story.reason,
            article_text=article_text,
            image_url=candidate.image_url,
        )
        draft = run_writer(payload)

        print("\n--- ПОСТ ---")
        print(f"**{draft.headline}**\n")
        print(draft.body)
        print(f"\n[Источник: {candidate.source}]({candidate.url})")
        return

    print("Не удалось получить текст ни одной статьи.")


if __name__ == "__main__":
    main()
