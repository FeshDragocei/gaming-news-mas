"""Тесты Publisher без реальной сети."""
from datetime import datetime, timezone

from core.config import Settings
from core.images import ImageResult
from core.media import MediaError
from core.orchestrator import ApprovedPost
from core.publisher import Publisher
from core.state import StateData, StateStore, record_approved
from harness.curator_schema import Candidate
from harness.editor_schema import EditorOutput, EditorInput
from harness.writer_schema import WriterOutput, WriterInput

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
URL = "https://example.com/test"


def make_post(body: str | None = None, with_image: bool = True) -> ApprovedPost:
    candidate = Candidate(
        id="test",
        title="Новость",
        source="Test",
        url=URL,
        published_at=NOW.isoformat(),
        image_url="https://example.com/img.jpg" if with_image else None,
    )
    draft = WriterOutput(
        headline="Заголовок поста",
        body=body or ("Тело поста. " * 20),
    )
    image = (
        ImageResult(url="https://example.com/img.jpg", source="rss")
        if with_image
        else None
    )
    return ApprovedPost(
        candidate=candidate,
        draft=draft,
        image=image,
        editor_verdict=EditorOutput(verdict="approve"),
        rewrites=0,
        approved_at=NOW.isoformat(),
        category="release",
        reason="test",
    )


def make_settings(**overrides) -> Settings:
    values = {
        "telegram_bot_token": "token",
        "telegram_chat_id": "channel",
        "telegram_moderator_chat_id": "moderator",
        "timezone": "UTC",
        "allowed_hours": list(range(24)),
        "min_interval_minutes": 0,
        "max_posts_per_day": 10,
        "approval_timeout_seconds": 60,
    }
    values.update(overrides)
    return Settings(**values)


class FakeTelegram:
    def __init__(self, actions: list[str] | None = None) -> None:
        self.actions = list(actions or [])
        self.sent: list[dict] = []
        self.photos: list[dict] = []
        self.answered: list[tuple] = []
        self._message_id = 100
        self._update_id = 1
        self._preview_id: int | None = None

    def _next_message_id(self) -> int:
        self._message_id += 1
        return self._message_id

    def _update(self, payload: dict) -> dict:
        payload = {"update_id": self._update_id, **payload}
        self._update_id += 1
        return payload

    def send_message(
        self,
        chat_id,
        text,
        reply_markup=None,
        parse_mode="HTML",
        disable_web_page_preview=True,
    ):
        message_id = self._next_message_id()
        self.sent.append(
            {
                "chat_id": chat_id,
                "text": text,
                "reply_markup": reply_markup,
                "message_id": message_id,
            }
        )
        if reply_markup and chat_id == "moderator":
            self._preview_id = message_id
        return {"message_id": message_id}

    def send_photo(
        self,
        chat_id,
        photo,
        filename,
        caption,
        reply_markup=None,
        parse_mode="HTML",
    ):
        message_id = self._next_message_id()
        self.photos.append(
            {
                "chat_id": chat_id,
                "photo": photo,
                "caption": caption,
                "reply_markup": reply_markup,
                "message_id": message_id,
            }
        )
        if reply_markup and chat_id == "moderator":
            self._preview_id = message_id
        return {"message_id": message_id}

    def answer_callback_query(self, callback_query_id, text=None):
        self.answered.append((callback_query_id, text))
        return True

    def get_updates(self, offset=None, timeout=25, allowed_updates=None):
        if offset == -1:
            return []
        if not self.actions:
            return []
        action = self.actions.pop(0)
        if action == "approve":
            return [
                self._update(
                    {
                        "callback_query": {
                            "id": f"q{self._update_id}",
                            "data": "approve:test",
                        }
                    }
                )
            ]
        if action == "skip":
            return [
                self._update(
                    {
                        "callback_query": {
                            "id": f"q{self._update_id}",
                            "data": "skip:test",
                        }
                    }
                )
            ]
        if action == "rewrite":
            return [
                self._update(
                    {
                        "callback_query": {
                            "id": f"q{self._update_id}",
                            "data": "rewrite:test",
                        }
                    }
                )
            ]
        if action == "feedback":
            return [
                self._update(
                    {
                        "message": {
                            "reply_to_message": {
                                "message_id": self._preview_id
                            },
                            "text": "Сделай короче",
                        }
                    }
                )
            ]
        return []


class FakeMedia:
    def __init__(self, data: bytes = b"image", error=None) -> None:
        self.data = data
        self.error = error

    def prepare(self, url: str) -> bytes:
        if self.error:
            raise self.error
        return self.data


class FakeWriter:
    def __init__(self) -> None:
        self.feedback: list[str | None] = []

    def __call__(self, payload: WriterInput, feedback=None):
        self.feedback.append(feedback)
        return WriterOutput(
            headline="Новый заголовок",
            body="Новое тело поста. " * 20,
        )


class FakeEditor:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, payload: EditorInput):
        self.calls += 1
        return EditorOutput(verdict="approve")


def build_publisher(
    tmp_path,
    telegram: FakeTelegram,
    *,
    settings: Settings | None = None,
    media=None,
    writer=None,
    editor=None,
) -> Publisher:
    return Publisher(
        settings=settings or make_settings(),
        telegram=telegram,
        state_store=StateStore(tmp_path / "state.json"),
        media=media or FakeMedia(),
        writer=writer or FakeWriter(),
        editor=editor or FakeEditor(),
        article_fetcher=lambda url: "Текст статьи. " * 40,
        clock=lambda: NOW,
        sleep=lambda seconds: None,
    )


def channel_sends(telegram: FakeTelegram) -> list[dict]:
    return [
        item
        for item in telegram.sent + telegram.photos
        if item["chat_id"] == "channel"
    ]


def test_approve_publishes_to_channel(tmp_path):
    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(tmp_path, telegram)

    result = publisher.publish([make_post()])

    assert len(result.published) == 1
    assert result.published[0].message_id > 0
    assert channel_sends(telegram)
    state = StateStore(tmp_path / "state.json").load()
    assert state.published_urls == [URL]
    assert state.approved_urls == []


def test_skip_rejects(tmp_path):
    telegram = FakeTelegram(["skip"])
    publisher = build_publisher(tmp_path, telegram)

    result = publisher.publish([make_post()])

    assert len(result.skipped) == 1
    assert result.skipped[0].reason == "human skip"
    assert channel_sends(telegram) == []
    state = StateStore(tmp_path / "state.json").load()
    assert len(state.rejected) == 1
    assert state.rejected[0].url == URL


def test_rewrite_then_approve(tmp_path):
    telegram = FakeTelegram(["rewrite", "feedback", "approve"])
    writer = FakeWriter()
    editor = FakeEditor()
    publisher = build_publisher(
        tmp_path, telegram, writer=writer, editor=editor
    )

    result = publisher.publish([make_post()])

    assert len(result.published) == 1
    assert writer.feedback == ["Сделай короче"]
    assert editor.calls == 1


def test_timeout_goes_to_pending(tmp_path):
    telegram = FakeTelegram([])
    publisher = build_publisher(
        tmp_path,
        telegram,
        settings=make_settings(approval_timeout_seconds=0),
    )

    result = publisher.publish([make_post()])

    assert len(result.pending) == 1
    assert result.pending[0].reason == "moderation timeout"
    assert channel_sends(telegram) == []


def test_schedule_blocks_publication(tmp_path):
    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(
        tmp_path,
        telegram,
        settings=make_settings(allowed_hours=[9]),
    )

    result = publisher.publish([make_post()])

    assert len(result.pending) == 1
    assert "outside allowed hours" in result.pending[0].reason
    assert channel_sends(telegram) == []


def test_dry_run_does_not_publish(tmp_path):
    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(tmp_path, telegram)

    result = publisher.publish([make_post()], dry_run=True)

    assert len(result.published) == 1
    assert channel_sends(telegram) == []
    state = StateStore(tmp_path / "state.json").load()
    assert state.published_urls == []


def test_dry_run_does_not_leave_approved(tmp_path):
    state = StateData()
    record_approved(state, [URL])
    StateStore(tmp_path / "state.json").save(state)

    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(tmp_path, telegram)

    result = publisher.publish([make_post()], dry_run=True)

    assert len(result.published) == 1
    saved = StateStore(tmp_path / "state.json").load()
    assert saved.approved_urls == []
    assert saved.published_urls == []


def test_long_caption_sends_photo_and_text(tmp_path):
    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(tmp_path, telegram)
    publisher.caption_limit = 50

    result = publisher.publish([make_post(body="Очень длинный текст. " * 80)])

    assert len(result.published) == 1
    channel_photos = [
        item for item in telegram.photos if item["chat_id"] == "channel"
    ]
    channel_messages = [
        item for item in telegram.sent if item["chat_id"] == "channel"
    ]
    assert len(channel_photos) == 1
    assert len(channel_messages) == 1
    assert "Очень длинный текст" not in channel_photos[0]["caption"]


def test_media_failure_uses_placeholder(tmp_path):
    placeholder = tmp_path / "placeholder.jpg"
    placeholder.write_bytes(b"placeholder-bytes")
    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(
        tmp_path,
        telegram,
        settings=make_settings(placeholder_path=placeholder),
        media=FakeMedia(error=MediaError("broken image")),
    )

    result = publisher.publish([make_post()])

    assert len(result.published) == 1
    assert result.published[0].image_used is True
    channel_photos = [
        item for item in telegram.photos if item["chat_id"] == "channel"
    ]
    assert len(channel_photos) == 1
    assert channel_photos[0]["photo"] == b"placeholder-bytes"


def test_media_failure_without_placeholder_publishes_text(tmp_path):
    telegram = FakeTelegram(["approve"])
    publisher = build_publisher(
        tmp_path,
        telegram,
        settings=make_settings(
            placeholder_path=tmp_path / "missing.jpg"
        ),
        media=FakeMedia(error=MediaError("broken image")),
    )

    result = publisher.publish([make_post()])

    assert len(result.published) == 1
    assert result.published[0].image_used is False
    channel_photos = [
        item for item in telegram.photos if item["chat_id"] == "channel"
    ]
    channel_messages = [
        item for item in telegram.sent if item["chat_id"] == "channel"
    ]
    assert channel_photos == []
    assert len(channel_messages) == 1
