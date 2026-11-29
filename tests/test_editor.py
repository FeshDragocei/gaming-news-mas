"""Тесты Editor."""
import json
from types import SimpleNamespace

import pytest

from harness.editor import EditorError, run_editor
from harness.editor_schema import EditorInput


def make_input() -> EditorInput:
    return EditorInput(
        headline="GTA 6 установила рекорд PlayStation",
        body=(
            "Sony сообщила, что GTA 6 стала самой успешной игрой "
            "в истории PlayStation. "
        )
        * 5,
        article_text=(
            "Sony сообщила, что GTA 6 стала самой успешной игрой "
            "в истории PlayStation."
        ),
        source="GamesIndustry.biz",
        category="business",
        reason="Рекорд запуска.",
    )


class FakeClient:
    def __init__(self, payloads: list[str]) -> None:
        self.payloads = payloads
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


def test_approve():
    payload = json.dumps(
        {"verdict": "approve", "issues": [], "feedback": ""}
    )
    result = run_editor(make_input(), client=FakeClient([payload]))
    assert result.verdict == "approve"


def test_rewrite():
    payload = json.dumps(
        {
            "verdict": "rewrite",
            "issues": ["Год 2023 не указан в статье"],
            "feedback": "Убери год или подтверди его по статье.",
        },
        ensure_ascii=False,
    )
    result = run_editor(make_input(), client=FakeClient([payload]))
    assert result.verdict == "rewrite"
    assert result.issues


def test_approve_with_issues_rejected():
    payload = json.dumps(
        {"verdict": "approve", "issues": ["x"], "feedback": ""}
    )
    with pytest.raises(EditorError):
        run_editor(make_input(), client=FakeClient([payload]))


def test_rewrite_without_feedback_rejected():
    payload = json.dumps(
        {"verdict": "rewrite", "issues": ["x"], "feedback": ""}
    )
    with pytest.raises(EditorError):
        run_editor(make_input(), client=FakeClient([payload]))


def test_invalid_json_rejected():
    with pytest.raises(EditorError):
        run_editor(make_input(), client=FakeClient(["not json"]))
