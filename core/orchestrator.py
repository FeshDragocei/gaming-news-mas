"""Детерминированный оркестратор новостного пайплайна."""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

from core.articles import fetch_article_text
from core.images import ImageResolver, ImageResult
from core.state import (
    StateStore,
    filter_seen,
    merge_backlog,
    prune_state,
    record_approved,
    record_rejected,
    set_backlog,
    utc_now,
)
from harness.curator import run_curator
from harness.curator_schema import Candidate, CuratorOutput
from harness.editor import run_editor
from harness.editor_schema import EditorInput, EditorOutput
from harness.writer import run_writer
from harness.writer_schema import WriterInput, WriterOutput


class PipelineConfig(BaseModel):
    max_posts: int = 10
    max_rewrites: int = 2
    min_article_chars: int = 200
    rejected_ttl_hours: int = 24
    backlog_ttl_hours: int = 48
    state_path: Path = Path("state/pipeline_state.json")
    delay_between_posts_seconds: float = 0.0


class ApprovedPost(BaseModel):
    candidate: Candidate
    draft: WriterOutput
    image: ImageResult | None = None
    editor_verdict: EditorOutput
    rewrites: int = 0
    approved_at: str
    category: str = "other"
    reason: str = ""


class RejectedPost(BaseModel):
    candidate: Candidate
    draft: WriterOutput | None = None
    editor_verdict: EditorOutput | None = None
    rewrites: int = 0
    reason: str = ""


class PipelineError(BaseModel):
    candidate_id: str | None = None
    url: str | None = None
    stage: str
    error: str


class PipelineResult(BaseModel):
    run_id: str
    approved: list[ApprovedPost] = Field(default_factory=list)
    rejected: list[RejectedPost] = Field(default_factory=list)
    errors: list[PipelineError] = Field(default_factory=list)
    backlog: list[Candidate] = Field(default_factory=list)
    stats: dict[str, int] = Field(default_factory=dict)


class Orchestrator:
    """Связывает RSS, Curator, Writer, Editor и состояние в один прогон."""

    def __init__(
        self,
        *,
        config: PipelineConfig | None = None,
        state_store: StateStore | None = None,
        curator: Callable[..., CuratorOutput] = run_curator,
        writer: Callable[..., WriterOutput] = run_writer,
        editor: Callable[..., EditorOutput] = run_editor,
        article_fetcher: Callable[[str], str] = fetch_article_text,
        image_resolver: ImageResolver | None = None,
        candidate_fetcher: Callable[[], list[Candidate]] | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.config = config or PipelineConfig()
        self.state_store = state_store or StateStore(self.config.state_path)
        self.curator = curator
        self.writer = writer
        self.editor = editor
        self.article_fetcher = article_fetcher
        self.image_resolver = image_resolver or ImageResolver()
        self.candidate_fetcher = candidate_fetcher
        self.clock = clock

    def run(
        self,
        candidates: list[Candidate] | None = None,
        *,
        max_posts: int | None = None,
    ) -> PipelineResult:
        now = self.clock()
        run_id = now.strftime("%Y%m%dT%H%M%SZ")
        state = self.state_store.load()
        prune_state(
            state,
            now=now,
            rejected_ttl_hours=self.config.rejected_ttl_hours,
            backlog_ttl_hours=self.config.backlog_ttl_hours,
        )

        if candidates is None:
            if self.candidate_fetcher is None:
                raise ValueError("candidates or candidate_fetcher is required")
            candidates = self.candidate_fetcher()

        merged = merge_backlog(filter_seen(candidates, state), state)
        if not merged:
            return PipelineResult(run_id=run_id, stats={"candidates": 0})

        curated = self.curator(
            merged,
            max_posts=(
                self.config.max_posts
                if max_posts is None
                else max_posts
            ),
        )
        by_id = {candidate.id: candidate for candidate in merged}

        approved: list[ApprovedPost] = []
        rejected: list[RejectedPost] = []
        errors: list[PipelineError] = []

        for story in curated.selected:
            candidate = by_id.get(story.candidate_id)
            if candidate is None:
                errors.append(
                    PipelineError(
                        candidate_id=story.candidate_id,
                        stage="resolve",
                        error="candidate not found",
                    )
                )
                continue

            try:
                article = self.article_fetcher(candidate.url)
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    PipelineError(
                        candidate_id=candidate.id,
                        url=candidate.url,
                        stage="article",
                        error=str(exc),
                    )
                )
                record_rejected(
                    state,
                    [candidate.url],
                    f"article error: {exc}",
                    now,
                )
                continue

            if len(article) < self.config.min_article_chars:
                errors.append(
                    PipelineError(
                        candidate_id=candidate.id,
                        url=candidate.url,
                        stage="article",
                        error=f"too short: {len(article)} chars",
                    )
                )
                record_rejected(
                    state,
                    [candidate.url],
                    "article too short",
                    now,
                )
                continue

            try:
                image = self.image_resolver.resolve(
                    candidate.url,
                    candidate.title,
                    candidate.image_url,
                )
                writer_input = WriterInput(
                    title=candidate.title,
                    source=candidate.source,
                    url=candidate.url,
                    category=story.category,
                    reason=story.reason,
                    article_text=article,
                    image_url=image.url if image else candidate.image_url,
                )

                draft = self.writer(writer_input)
                verdict = self._review(candidate, draft, article, story)
                rewrites = 0

                while (
                    verdict.verdict == "rewrite"
                    and rewrites < self.config.max_rewrites
                ):
                    rewrites += 1
                    draft = self.writer(
                        writer_input,
                        feedback=verdict.feedback,
                    )
                    verdict = self._review(candidate, draft, article, story)

                if verdict.verdict == "approve":
                    approved.append(
                        ApprovedPost(
                            candidate=candidate,
                            draft=draft,
                            image=image,
                            editor_verdict=verdict,
                            rewrites=rewrites,
                            approved_at=self.clock().isoformat(),
                            category=story.category,
                            reason=story.reason,
                        )
                    )
                else:
                    rejected.append(
                        RejectedPost(
                            candidate=candidate,
                            draft=draft,
                            editor_verdict=verdict,
                            rewrites=rewrites,
                            reason=verdict.feedback,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    PipelineError(
                        candidate_id=candidate.id,
                        url=candidate.url,
                        stage="pipeline",
                        error=str(exc),
                    )
                )

            if self.config.delay_between_posts_seconds > 0:
                time.sleep(self.config.delay_between_posts_seconds)

        record_approved(state, [post.candidate.url for post in approved])
        record_rejected(
            state,
            [post.candidate.url for post in rejected],
            "editor rejected",
            now,
        )
        backlog_candidates = [
            by_id[cid] for cid in curated.backlog if cid in by_id
        ]
        set_backlog(state, backlog_candidates, now)
        self.state_store.save(state)

        return PipelineResult(
            run_id=run_id,
            approved=approved,
            rejected=rejected,
            errors=errors,
            backlog=backlog_candidates,
            stats={
                "candidates": len(merged),
                "selected": len(curated.selected),
                "approved": len(approved),
                "rejected": len(rejected),
                "errors": len(errors),
                "backlog": len(backlog_candidates),
            },
        )

    def _review(
        self,
        candidate: Candidate,
        draft: WriterOutput,
        article: str,
        story,
    ) -> EditorOutput:
        return self.editor(
            EditorInput(
                headline=draft.headline,
                body=draft.body,
                article_text=article,
                source=candidate.source,
                category=story.category,
                reason=story.reason,
            )
        )
