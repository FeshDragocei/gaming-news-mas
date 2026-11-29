"""Golden-тесты Curator без живого API."""
import json
from types import SimpleNamespace

import pytest

from harness.curator import CuratorError, run_curator
from harness.curator_schema import Candidate


def make_candidate(idx: int, title: str = "Game news") -> Candidate:
    return Candidate(
        id=f"c{idx}",
        title=title,
        source="IGN",
        url=f"https://example.com/{idx}",
        published_at="2026-11-25T10:00:00Z",
        snippet="Короткий сниппет новости.",
    )


def story(idx: int, rank: int) -> dict:
    return {
        "candidate_id": f"c{idx}",
        "rank": rank,
        "category": "release",
        "status": "confirmed",
        "reason": "Важная новость для игрового канала.",
    }


class FakeClient:
    """Подменяет OpenAI-клиент, возвращая заранее заданный JSON."""

    def __init__(self, payload: dict, fenced: bool = False):
        self.payload = payload
        self.fenced = fenced
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        content = json.dumps(self.payload)
        if self.fenced:
            content = "```json\n" + content + "\n```"
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=content))
            ]
        )


def test_selects_up_to_max_posts():
    candidates = [make_candidate(i) for i in range(20)]
    payload = {"selected": [story(i, i + 1) for i in range(10)], "backlog": []}
    output = run_curator(candidates, max_posts=10, client=FakeClient(payload))
    assert len(output.selected) == 10


def test_allows_fewer_than_five():
    candidates = [make_candidate(i) for i in range(3)]
    payload = {"selected": [story(i, i + 1) for i in range(3)], "backlog": []}
    output = run_curator(candidates, max_posts=10, client=FakeClient(payload))
    assert len(output.selected) == 3


def test_rejects_unknown_candidate_id():
    candidates = [make_candidate(0)]
    payload = {
        "selected": [
            {
                "candidate_id": "nope",
                "rank": 1,
                "category": "release",
                "status": "confirmed",
                "reason": "Важная новость для игрового канала.",
            }
        ],
        "backlog": [],
    }
    with pytest.raises(CuratorError):
        run_curator(candidates, client=FakeClient(payload))


def test_rejects_duplicate_candidate_id():
    candidates = [make_candidate(0)]
    payload = {"selected": [story(0, 1), story(0, 2)], "backlog": []}
    with pytest.raises(CuratorError):
        run_curator(candidates, client=FakeClient(payload))


def test_rejects_duplicate_rank():
    candidates = [make_candidate(0), make_candidate(1)]
    payload = {"selected": [story(0, 1), story(1, 1)], "backlog": []}
    with pytest.raises(CuratorError):
        run_curator(candidates, client=FakeClient(payload))


def test_rejects_too_many_selected():
    candidates = [make_candidate(i) for i in range(12)]
    payload = {"selected": [story(i, i + 1) for i in range(12)], "backlog": []}
    with pytest.raises(CuratorError):
        run_curator(candidates, max_posts=10, client=FakeClient(payload))


def test_empty_candidates_returns_empty():
    output = run_curator([], client=FakeClient({}))
    assert output.selected == []
    assert output.backlog == []


def test_strips_markdown_fence():
    candidates = [make_candidate(0)]
    payload = {"selected": [story(0, 1)], "backlog": []}
    output = run_curator(candidates, client=FakeClient(payload, fenced=True))
    assert len(output.selected) == 1
