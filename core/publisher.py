"""Publisher: превью модератору, аппрув и публикация в канал."""
from __future__ import annotations

import html
import time
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from core.articles import fetch_article_text
from core.config import Settings
from core.media import MediaError, MediaProcessor
from core.orchestrator import ApprovedPost
from core.schedule import ScheduleConfig, check_schedule
from core.state import (
    StateData,
    StateStore,
    record_published,
    record_rejected,
    utc_now,
)
from core.telegram import TelegramClient
from harness.curator_schema import Candidate
from harness.editor import run_editor
from harness.editor_schema import EditorInput, EditorOutput
from harness.writer import run_writer
from harness.writer_schema import WriterInput, WriterOutput


class PublishedPost(BaseModel):
    candidate: Candidate
    draft: WriterOutput
    message_id: int
    published_at: str
    image_used: bool


class SkippedPost(BaseModel):
    candidate: Candidate
    draft: WriterOutput | None = None
    reason: str


class PendingPost(BaseModel):
    candidate: Candidate
    draft: WriterOutput
    reason: str


class PublishError(BaseModel):
    candidate_id: str | None = None
    stage: str
    error: str


class PublishResult(BaseModel):
    published: list[PublishedPost] = Field(default_factory=list)
    skipped: list[SkippedPost] = Field(default_factory=list)
    pending: list[PendingPost] = Field(default_factory=list)
    errors: list[PublishError] = Field(default_factory=list)


class PublishOutcome(BaseModel):
    published: bool
    reason: str = ""
    post: PublishedPost | None = None


def render_post_html(post: ApprovedPost, draft: WriterOutput) -> str:
    headline = html.escape(draft.headline.strip())
    body = html.escape(draft.body.strip())
    source = html.escape(post.candidate.source)
    url = html.escape(post.candidate.url, quote=True)
    return (
        f"<b>{headline}</b>\n\n{body}\n\n"
        f'<a href="{url}">Источник: {source}</a>'
    )


def plain_caption(post: ApprovedPost, draft: WriterOutput) -> str:
    return (
        f"{draft.headline.strip()}\n\n"
        f"{draft.body.strip()}\n\n"
        f"Источник: {post.candidate.source}"
    )


class Publisher:
    """Проводит одобренные Editor посты через модератора и публикует."""

    def __init__(
        self,
        *,
        settings: Settings,
        telegram: TelegramClient,
        state_store: StateStore,
        media: MediaProcessor | None = None,
        writer: Callable[..., WriterOutput] = run_writer,
        editor: Callable[..., EditorOutput] = run_editor,
        article_fetcher: Callable[[str], str] = fetch_article_text,
        schedule_config: ScheduleConfig | None = None,
        max_human_rewrites: int = 2,
        caption_limit: int = 1024,
        poll_seconds: int = 5,
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.telegram = telegram
        self.state_store = state_store
        self.media = media or MediaProcessor()
        self.writer = writer
        self.editor = editor
        self.article_fetcher = article_fetcher
        self.schedule_config = schedule_config or ScheduleConfig(
            allowed_hours=settings.allowed_hours,
            min_interval_minutes=settings.min_interval_minutes,
            max_posts_per_day=settings.max_posts_per_day,
            post_interval_minutes=settings.post_interval_minutes,
        )
        self.max_human_rewrites = max_human_rewrites
        self.caption_limit = caption_limit
        self.poll_seconds = poll_seconds
        self.clock = clock
        self.sleep = sleep

    def publish(
        self,
        posts: list[ApprovedPost],
        *,
        dry_run: bool = False,
    ) -> PublishResult:
        state = self.state_store.load()
        result = PublishResult()

        for post in posts:
            try:
                self._process(post, state, result, dry_run=dry_run)
            except Exception as exc:  # noqa: BLE001
                result.errors.append(
                    PublishError(
                        candidate_id=post.candidate.id,
                        stage="publish",
                        error=str(exc),
                    )
                )
                record_rejected(
                    state,
                    [post.candidate.url],
                    f"publisher error: {exc}",
                    self.clock(),
                )

        self.state_store.save(state)
        return result

    def send_preview(self, post: ApprovedPost) -> int:
        """Отправить превью в чат модератора и вернуть message_id."""
        media = self._prepare_media(post)
        return self._send_preview(post, post.draft, media)

    def publish_post(
        self,
        post: ApprovedPost,
        state: StateData | None = None,
        media: bytes | None = None,
        *,
        media_ready: bool = False,
    ) -> PublishOutcome:
        """Опубликовать пост в канал с проверкой расписания."""
        save_after = state is None
        state = state or self.state_store.load()
        now_local = self.clock().astimezone(
            ZoneInfo(self.settings.timezone)
        )
        schedule = check_schedule(now_local, state, self.schedule_config)
        if not schedule.allowed:
            return PublishOutcome(
                published=False,
                reason=schedule.reason,
            )

        if not media_ready:
            media = self._prepare_media(post)
        sent = self._send_to_channel(post, post.draft, media)
        record_published(state, [post.candidate.url], self.clock())
        if save_after:
            self.state_store.save(state)

        return PublishOutcome(
            published=True,
            post=PublishedPost(
                candidate=post.candidate,
                draft=post.draft,
                message_id=int(sent["message_id"]),
                published_at=self.clock().isoformat(),
                image_used=media is not None,
            ),
        )

    def publish_immediately(
        self,
        post: ApprovedPost,
        state: StateData | None = None,
    ) -> PublishedPost:
        """Опубликовать пост сейчас, без проверки окна и слота.

        Только для ручного теста/первой публикации. Штатный путь — publish_post.
        """
        save_after = state is None
        state = state or self.state_store.load()
        media = self._prepare_media(post)
        sent = self._send_to_channel(post, post.draft, media)
        record_published(state, [post.candidate.url], self.clock())
        if save_after:
            self.state_store.save(state)
        return PublishedPost(
            candidate=post.candidate,
            draft=post.draft,
            message_id=int(sent["message_id"]),
            published_at=self.clock().isoformat(),
            image_used=media is not None,
        )

    def reject_post(self, post: ApprovedPost, reason: str) -> None:
        """Зафиксировать отказ и освободить URL для будущих прогонов."""
        state = self.state_store.load()
        record_rejected(
            state,
            [post.candidate.url],
            reason,
            self.clock(),
        )
        self.state_store.save(state)

    def discard_post(self, post: ApprovedPost) -> None:
        """Убрать пост из approved без публикации (dry-run)."""
        state = self.state_store.load()
        if post.candidate.url in state.approved_urls:
            state.approved_urls.remove(post.candidate.url)
        self.state_store.save(state)

    def rewrite_post(
        self,
        post: ApprovedPost,
        feedback: str,
    ) -> ApprovedPost:
        """Переписать пост по замечаниям человека и прогнать Editor."""
        article = self.article_fetcher(post.candidate.url)
        writer_input = WriterInput(
            title=post.candidate.title,
            source=post.candidate.source,
            url=post.candidate.url,
            category=post.category,
            reason=post.reason,
            article_text=article,
            image_url=post.image.url if post.image else None,
        )
        draft = self.writer(
            writer_input,
            feedback=feedback or "Перепиши пост.",
        )
        verdict = self.editor(
            EditorInput(
                headline=draft.headline,
                body=draft.body,
                article_text=article,
                source=post.candidate.source,
                category=post.category,
                reason=post.reason,
            )
        )
        return post.model_copy(
            update={
                "draft": draft,
                "editor_verdict": verdict,
                "rewrites": post.rewrites + 1,
            }
        )

    def _process(
        self,
        post: ApprovedPost,
        state,
        result: PublishResult,
        *,
        dry_run: bool,
    ) -> None:
        draft = post.draft
        rewrites = 0

        while True:
            media = self._prepare_media(post)
            preview_id = self._send_preview(post, draft, media)
            decision, feedback = self._wait_for_decision(
                post.candidate.id, preview_id
            )

            if decision == "timeout":
                record_rejected(
                    state,
                    [post.candidate.url],
                    "moderation timeout",
                    self.clock(),
                )
                result.pending.append(
                    PendingPost(
                        candidate=post.candidate,
                        draft=draft,
                        reason="moderation timeout",
                    )
                )
                return

            if decision == "skip":
                record_rejected(
                    state,
                    [post.candidate.url],
                    "human skip",
                    self.clock(),
                )
                result.skipped.append(
                    SkippedPost(
                        candidate=post.candidate,
                        draft=draft,
                        reason="human skip",
                    )
                )
                return

            if decision == "approve":
                if dry_run:
                    # dry-run не публикует и не блокирует новость
                    if post.candidate.url in state.approved_urls:
                        state.approved_urls.remove(post.candidate.url)
                    result.published.append(
                        PublishedPost(
                            candidate=post.candidate,
                            draft=draft,
                            message_id=0,
                            published_at=self.clock().isoformat(),
                            image_used=media is not None,
                        )
                    )
                    return

                outcome = self.publish_post(
                    post,
                    state,
                    media,
                    media_ready=True,
                )
                if not outcome.published:
                    record_rejected(
                        state,
                        [post.candidate.url],
                        f"schedule: {outcome.reason}",
                        self.clock(),
                    )
                    result.pending.append(
                        PendingPost(
                            candidate=post.candidate,
                            draft=draft,
                            reason=outcome.reason,
                        )
                    )
                    return
                result.published.append(outcome.post)
                return

            # rewrite от человека
            if rewrites >= self.max_human_rewrites:
                record_rejected(
                    state,
                    [post.candidate.url],
                    "human rewrite limit",
                    self.clock(),
                )
                result.skipped.append(
                    SkippedPost(
                        candidate=post.candidate,
                        draft=draft,
                        reason="human rewrite limit",
                    )
                )
                return

            rewrites += 1
            post = self.rewrite_post(
                post,
                feedback or "Перепиши пост.",
            )
            draft = post.draft

    def _prepare_media(self, post: ApprovedPost) -> bytes | None:
        url = post.image.url if post.image else post.candidate.image_url
        if url:
            try:
                return self.media.prepare(url)
            except MediaError:
                pass
        return self._load_placeholder()

    def _load_placeholder(self) -> bytes | None:
        path = self.settings.placeholder_path
        try:
            if path.exists():
                return path.read_bytes()
        except OSError:
            return None
        return None

    def _send_preview(
        self,
        post: ApprovedPost,
        draft: WriterOutput,
        media: bytes | None,
    ) -> int:
        header = (
            "<b>Превью поста</b>\n"
            f"Источник: {html.escape(post.candidate.source)}\n"
            f"Категория: {html.escape(post.category)}\n"
            f"Переписываний Editor: {post.rewrites}\n"
            "Для переписывания ответьте на сообщение с постом "
            "текстом с замечаниями."
        )
        self.telegram.send_message(
            self.settings.telegram_moderator_chat_id,
            header,
        )

        keyboard = {
            "inline_keyboard": [
                [
                    {
                        "text": "Опубликовать",
                        "callback_data": f"approve:{post.candidate.id}",
                    },
                    {
                        "text": "Переписать",
                        "callback_data": f"rewrite:{post.candidate.id}",
                    },
                    {
                        "text": "Пропустить",
                        "callback_data": f"skip:{post.candidate.id}",
                    },
                ]
            ]
        }
        caption = render_post_html(post, draft)

        if media:
            response = self.telegram.send_photo(
                self.settings.telegram_moderator_chat_id,
                media,
                f"{post.candidate.id}.jpg",
                caption=caption,
                reply_markup=keyboard,
            )
        else:
            response = self.telegram.send_message(
                self.settings.telegram_moderator_chat_id,
                caption,
                reply_markup=keyboard,
            )
        return int(response["message_id"])

    def _send_to_channel(
        self,
        post: ApprovedPost,
        draft: WriterOutput,
        media: bytes | None,
    ) -> dict:
        caption = render_post_html(post, draft)
        visible = plain_caption(post, draft)

        if media and len(visible) <= self.caption_limit:
            return self.telegram.send_photo(
                self.settings.telegram_chat_id,
                media,
                f"{post.candidate.id}.jpg",
                caption=caption,
            )

        if media:
            photo = self.telegram.send_photo(
                self.settings.telegram_chat_id,
                media,
                f"{post.candidate.id}.jpg",
                caption=f"<b>{html.escape(draft.headline.strip())}</b>",
            )
            self.telegram.send_message(
                self.settings.telegram_chat_id,
                caption,
            )
            return photo

        return self.telegram.send_message(
            self.settings.telegram_chat_id,
            caption,
        )

    def _current_offset(self) -> int | None:
        updates = self.telegram.get_updates(offset=-1, timeout=0)
        if updates:
            return updates[-1]["update_id"] + 1
        return None

    def _wait_for_decision(
        self,
        post_id: str,
        preview_message_id: int,
    ) -> tuple[str, str | None]:
        deadline = time.monotonic() + self.settings.approval_timeout_seconds
        offset = self._current_offset()

        while time.monotonic() < deadline:
            updates = self.telegram.get_updates(
                offset=offset,
                timeout=self.poll_seconds,
                allowed_updates=["callback_query", "message"],
            )

            for update in updates:
                offset = int(update["update_id"]) + 1
                query = update.get("callback_query") or {}
                action, _, got_id = str(query.get("data", "")).partition(":")

                if got_id == post_id and action in ("approve", "skip"):
                    self.telegram.answer_callback_query(
                        str(query["id"]), "Принято"
                    )
                    return action, None

                if got_id == post_id and action == "rewrite":
                    self.telegram.answer_callback_query(
                        str(query["id"]),
                        "Ответьте на сообщение с постом текстом",
                    )
                    continue

                message = update.get("message") or {}
                reply_to = (message.get("reply_to_message") or {}).get(
                    "message_id"
                )
                text = str(message.get("text") or "").strip()
                if reply_to == preview_message_id and text:
                    return "rewrite", text[:1000]

            if not updates:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    self.sleep(min(self.poll_seconds, remaining))

        return "timeout", None
