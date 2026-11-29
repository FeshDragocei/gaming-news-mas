"""Живой прогон оркестратора: RSS → Curator → Writer → Editor → результат."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core.orchestrator import Orchestrator, PipelineConfig  # noqa: E402
from core.rss import fetch_candidates, load_sources  # noqa: E402
from core.state import StateStore  # noqa: E402


def main() -> None:
    sources = load_sources(ROOT / "config" / "sources.yaml")
    candidates = fetch_candidates(sources, per_feed=5, limit=60)
    print(f"Кандидатов: {len(candidates)}")

    config = PipelineConfig(
        max_posts=2,
        state_path=ROOT / "state" / "pipeline_state.json",
    )
    orchestrator = Orchestrator(
        config=config,
        state_store=StateStore(config.state_path),
    )
    result = orchestrator.run(candidates)

    print(f"\nПрогон: {result.run_id}")
    print(f"Статистика: {result.stats}")

    for post in result.approved:
        print("\n" + "=" * 60)
        print(f"Источник: {post.candidate.source}")
        print(f"URL: {post.candidate.url}")
        print(f"Переписываний: {post.rewrites}")
        if post.image:
            print(f"Картинка: {post.image.url} ({post.image.source})")
        print("-" * 60)
        print(f"**{post.draft.headline}**\n")
        print(post.draft.body)
        print(f"\n[Источник: {post.candidate.source}]({post.candidate.url})")

    for post in result.rejected:
        print("\n" + "=" * 60)
        print(f"ОТКЛОНЁН: {post.candidate.title}")
        print(f"Причина: {post.reason}")

    for error in result.errors:
        print(f"\nОШИБКА [{error.stage}] {error.candidate_id}: {error.error}")


if __name__ == "__main__":
    main()
