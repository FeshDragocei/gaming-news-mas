"""Живая проверка resolver'а картинок."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.images import ImageResolver  # noqa: E402

CASES = [
    (
        "https://www.videogameschronicle.com/news/cyberpunk-2s-development-team-has-grown-with-plans-to-get-even-bigger-next-year/",
        "Cyberpunk 2 development team",
    ),
    (
        "https://insider-gaming.com/showa-american-story-releasing-october-2027/",
        "Showa American Story",
    ),
]


def main() -> None:
    resolver = ImageResolver()
    for url, title in CASES:
        result = resolver.resolve(url, title)
        print(f"{title}\n  -> {result}\n")


if __name__ == "__main__":
    main()
