"""Живой цикл Curator → Writer → Editor → rewrite."""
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
from harness.editor import run_editor  # noqa: E402
from harness.editor_schema import EditorInput  # noqa: E402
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
            print(f"Пропуск {candidate.source}: мало текста.")
            continue

        writer_input = WriterInput(
            title=candidate.title,
            source=candidate.source,
            url=candidate.url,
            category=story.category,
            reason=story.reason,
            article_text=article_text,
            image_url=candidate.image_url,
        )

        print(f"\nИсточник: {candidate.source}")
        print(f"Статья: {candidate.url}")

        draft = run_writer(writer_input)
        print("\n--- ЧЕРНОВИК ---")
        print(f"**{draft.headline}**\n")
        print(draft.body)

        editor_input = EditorInput(
            headline=draft.headline,
            body=draft.body,
            article_text=article_text,
            source=candidate.source,
            category=story.category,
            reason=story.reason,
        )
        verdict = run_editor(editor_input)
        print(f"\n--- ВЕРДИКТ ---\n{verdict.verdict}")
        for issue in verdict.issues:
            print(f"  - {issue}")

        if verdict.verdict == "rewrite":
            print(f"\nFeedback: {verdict.feedback}")
            draft2 = run_writer(writer_input, feedback=verdict.feedback)
            print("\n--- ПЕРЕПИСАНО ---")
            print(f"**{draft2.headline}**\n")
            print(draft2.body)

            verdict2 = run_editor(
                EditorInput(
                    headline=draft2.headline,
                    body=draft2.body,
                    article_text=article_text,
                    source=candidate.source,
                    category=story.category,
                    reason=story.reason,
                )
            )
            print(f"\n--- ВЕРДИКТ 2 ---\n{verdict2.verdict}")
            for issue in verdict2.issues:
                print(f"  - {issue}")
        return

    print("Не удалось получить текст ни одной статьи.")


if __name__ == "__main__":
    main()
