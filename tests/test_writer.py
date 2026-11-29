"""Тесты Writer."""
import json
from types import SimpleNamespace

import pytest

from harness.writer import WriterError, run_writer
from harness.writer_schema import WriterInput

BODY = (
    "Это достаточно длинный текст новости, который передаёт суть события "
    "и объясняет, почему это важно для игровой индустрии. "
) * 4


def make_input() -> WriterInput:
    return WriterInput(
        title="GTA 6 установила рекорд PlayStation",
        source="GamesIndustry.biz",
        url="https://example.com/gta6",
        category="business",
        reason="Крупный индустриальный итог.",
        article_text="Sony сообщила, что GTA 6 стала самой успешной игрой в истории PlayStation.",
        image_url=None,
    )


class FakeClient:
    def __init__(self, payloads: list[str]):
        self.payloads = list(payloads)
        self.calls = 0
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        payload = self.payloads[min(self.calls, len(self.payloads) - 1)]
        self.calls += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=payload))]
        )


def valid_payload(
    headline: str = "GTA 6 установила рекорд PlayStation",
    body: str = BODY,
) -> str:
    return json.dumps({"headline": headline, "body": body}, ensure_ascii=False)


def test_valid_output():
    output = run_writer(make_input(), client=FakeClient([valid_payload()]))
    assert output.headline.startswith("GTA 6")
    assert len(output.body) >= 300


def test_emoji_rejected():
    payload = valid_payload(body=BODY + " 🎮")
    with pytest.raises(WriterError):
        run_writer(make_input(), client=FakeClient([payload]))


def test_hashtag_rejected():
    payload = valid_payload(body=BODY + " #GTA6")
    with pytest.raises(WriterError):
        run_writer(make_input(), client=FakeClient([payload]))


def test_short_body_rejected():
    payload = valid_payload(body="Слишком коротко.")
    with pytest.raises(WriterError):
        run_writer(make_input(), client=FakeClient([payload]))


def test_retry_succeeds():
    bad = valid_payload(body=BODY + " 🎮")
    good = valid_payload()
    output = run_writer(make_input(), client=FakeClient([bad, good]))
    assert output.headline == "GTA 6 установила рекорд PlayStation"


def test_invalid_json_rejected():
    with pytest.raises(WriterError):
        run_writer(make_input(), client=FakeClient(["not json"]))
