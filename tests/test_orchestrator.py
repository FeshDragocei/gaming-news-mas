"""Тесты оркестратора."""
from datetime import datetime, timezone

import pytest

from core.orchestrator import Orchestrator, PipelineConfig
from core.state import StateStore
from harness.curator_schema import Candidate, CuratorOutput, SelectedStory
from harness.editor_schema import EditorInput, EditorOutput
from harness.writer_schema import WriterInput, WriterOutput

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
ARTICLE = "Текст статьи про игры. " * 40


def make_candidate(cid: str, url: str | None = None) -> Candidate:
    return Candidate(
        id=cid,
        title=f"Новость {cid}",
        source="Test Source",
        url=url or f"https://example.com/{cid}",
        published_at=NOW.isoformat(),
        image_url=f"https://example.com/{cid}.jpg",
    )


def make_story(cid: str, rank: int = 1) -> SelectedStory:
    return SelectedStory(
        candidate_id=cid,
        rank=rank,
        category="release",
        status="confirmed",
        reason="Важная новость для нашей аудитории.",
    )


def make_draft(n: int = 1) -> WriterOutput:
    return WriterOutput(
        headline=f"Заголовок номер {n}",
        body="Тело поста. " * 20,
    )


def approve() -> EditorOutput:
    return EditorOutput(verdict="approve")


def rewrite() -> EditorOutput:
    return EditorOutput(
        verdict="rewrite",
        issues=["Искажён факт"],
        feedback="Перепроверь факт по статье.",
    )


class FakeImages:
    def __init__(self, result=None) -> None:
        self.result = result
        self.calls: list[tuple] = []

    def resolve(self, url, title, rss_image_url=None):
        self.calls.append((url, title, rss_image_url))
        return self.result


class FakeCurator:
    def __init__(
        self,
        selected: list[str] | list[list[str]],
        backlog: list[str] | None = None,
    ):
        self.selected = selected
        self.backlog = backlog or []
        self.calls: list[list[Candidate]] = []
        self.max_posts: list[int] = []

    def _selection_for_call(self) -> list[str]:
        if self.selected and isinstance(self.selected[0], list):
            index = min(len(self.calls) - 1, len(self.selected) - 1)
            return self.selected[index]
        return self.selected

    def __call__(self, candidates, max_posts=10):
        self.calls.append(list(candidates))
        self.max_posts.append(max_posts)
        selection = self._selection_for_call()
        return CuratorOutput(
            selected=[make_story(cid, i + 1) for i, cid in enumerate(selection)],
            backlog=self.backlog,
        )


class FakeWriter:
    def __init__(self, drafts: list[WriterOutput] | None = None):
        self.drafts = drafts or [make_draft(1)]
        self.calls: list[WriterInput] = []
        self.feedback: list[str | None] = []

    def __call__(self, payload, feedback=None):
        self.calls.append(payload)
        self.feedback.append(feedback)
        index = min(len(self.calls) - 1, len(self.drafts) - 1)
        return self.drafts[index]


class FakeEditor:
    def __init__(self, verdicts: list[EditorOutput]):
        self.verdicts = verdicts
        self.calls: list[EditorInput] = []

    def __call__(self, payload):
        self.calls.append(payload)
        index = min(len(self.calls) - 1, len(self.verdicts) - 1)
        return self.verdicts[index]


def build_orchestrator(
    tmp_path,
    *,
    curator,
    writer,
    editor,
    article_fetcher=None,
    images=None,
    config=None,
):
    return Orchestrator(
        config=config or PipelineConfig(state_path=tmp_path / "state.json"),
        state_store=StateStore(tmp_path / "state.json"),
        curator=curator,
        writer=writer,
        editor=editor,
        article_fetcher=article_fetcher or (lambda url: ARTICLE),
        image_resolver=images or FakeImages(),
        clock=lambda: NOW,
    )


def test_happy_path_approves_and_saves_state(tmp_path):
    candidates = [make_candidate("a"), make_candidate("b")]
    curator = FakeCurator(["a", "b"])
    writer = FakeWriter([make_draft(1), make_draft(2)])
    editor = FakeEditor([approve(), approve()])
    images = FakeImages()
    orch = build_orchestrator(
        tmp_path, curator=curator, writer=writer, editor=editor, images=images
    )

    result = orch.run(candidates)

    assert len(result.approved) == 2
    assert result.rejected == []
    assert result.errors == []
    assert result.stats["approved"] == 2
    assert len(writer.calls) == 2
    assert len(editor.calls) == 2
    assert len(images.calls) == 2

    saved = StateStore(tmp_path / "state.json").load()
    assert sorted(saved.approved_urls) == [
        "https://example.com/a",
        "https://example.com/b",
    ]
    assert saved.published_urls == []


def test_rewrite_then_approve(tmp_path):
    candidates = [make_candidate("a")]
    curator = FakeCurator(["a"])
    writer = FakeWriter([make_draft(1), make_draft(2)])
    editor = FakeEditor([rewrite(), approve()])
    orch = build_orchestrator(
        tmp_path, curator=curator, writer=writer, editor=editor
    )

    result = orch.run(candidates)

    assert len(result.approved) == 1
    assert result.approved[0].rewrites == 1
    assert writer.feedback == [None, "Перепроверь факт по статье."]
    assert result.rejected == []


def test_rewrite_exhausted_goes_to_rejected(tmp_path):
    candidates = [make_candidate("a")]
    curator = FakeCurator(["a"])
    writer = FakeWriter([make_draft(1), make_draft(2), make_draft(3)])
    editor = FakeEditor([rewrite(), rewrite(), rewrite()])
    orch = build_orchestrator(
        tmp_path,
        curator=curator,
        writer=writer,
        editor=editor,
        config=PipelineConfig(
            state_path=tmp_path / "state.json",
            max_rewrites=2,
        ),
    )

    result = orch.run(candidates)

    assert result.approved == []
    assert len(result.rejected) == 1
    assert result.rejected[0].rewrites == 2
    assert len(writer.calls) == 3
    assert len(editor.calls) == 3

    saved = StateStore(tmp_path / "state.json").load()
    assert saved.published_urls == []
    assert [entry.url for entry in saved.rejected] == ["https://example.com/a"]


def test_article_error_isolated(tmp_path):
    candidates = [make_candidate("bad"), make_candidate("good")]
    curator = FakeCurator(["bad", "good"])
    writer = FakeWriter([make_draft(1)])
    editor = FakeEditor([approve()])

    def fetcher(url):
        if url.endswith("/bad"):
            raise RuntimeError("network down")
        return ARTICLE

    orch = build_orchestrator(
        tmp_path,
        curator=curator,
        writer=writer,
        editor=editor,
        article_fetcher=fetcher,
    )

    result = orch.run(candidates)

    assert len(result.approved) == 1
    assert result.approved[0].candidate.id == "good"
    assert len(result.errors) == 1
    assert result.errors[0].candidate_id == "bad"
    assert result.errors[0].stage == "article"

    saved = StateStore(tmp_path / "state.json").load()
    assert "https://example.com/bad" in [
        entry.url for entry in saved.rejected
    ]


def test_short_article_skipped(tmp_path):
    candidates = [make_candidate("a")]
    curator = FakeCurator(["a"])
    writer = FakeWriter()
    editor = FakeEditor([approve()])
    orch = build_orchestrator(
        tmp_path,
        curator=curator,
        writer=writer,
        editor=editor,
        article_fetcher=lambda url: "мало",
    )

    result = orch.run(candidates)

    assert result.approved == []
    assert len(result.errors) == 1
    assert writer.calls == []


def test_seen_candidates_filtered(tmp_path):
    state = StateStore(tmp_path / "state.json")
    from core.state import StateData, record_published

    data = StateData()
    record_published(data, ["https://example.com/a"])
    state.save(data)

    curator = FakeCurator(["a"])
    writer = FakeWriter()
    editor = FakeEditor([approve()])
    orch = build_orchestrator(
        tmp_path, curator=curator, writer=writer, editor=editor
    )

    result = orch.run([make_candidate("a")])

    assert result.stats["candidates"] == 0
    assert curator.calls == []
    assert writer.calls == []


def test_backlog_persisted_and_reused(tmp_path):
    curator = FakeCurator([["a"], ["c"]], backlog=["b"])
    writer = FakeWriter([make_draft(1)])
    editor = FakeEditor([approve()])
    orch = build_orchestrator(
        tmp_path, curator=curator, writer=writer, editor=editor
    )

    first = orch.run([make_candidate("a"), make_candidate("b")])
    assert len(first.approved) == 1
    assert [c.id for c in first.backlog] == ["b"]

    saved = StateStore(tmp_path / "state.json").load()
    assert [entry.candidate.id for entry in saved.backlog] == ["b"]

    second = orch.run([make_candidate("c")])
    assert [c.id for c in curator.calls[-1]] == ["c", "b"]
    assert len(second.approved) == 1


def test_requires_candidates_or_fetcher(tmp_path):
    orch = build_orchestrator(
        tmp_path,
        curator=FakeCurator([]),
        writer=FakeWriter(),
        editor=FakeEditor([approve()]),
    )
    with pytest.raises(ValueError):
        orch.run()
