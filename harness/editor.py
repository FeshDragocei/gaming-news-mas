"""Запуск Editor."""
from __future__ import annotations

import json
import os
from pathlib import Path

from openai import OpenAI
from pydantic import ValidationError

from core.usage import record_response

from harness.editor_schema import EditorInput, EditorOutput

MODEL = "anthropic/claude-sonnet-5.5"
MAX_ATTEMPTS = 2
PROMPT_PATH = Path(__file__).with_name("editor.md")


class EditorError(RuntimeError):
    """Editor не смог выдать валидный вердикт."""


def _build_client() -> OpenAI:
    if not os.getenv("OPENROUTER_API_KEY"):
        raise EditorError("OPENROUTER_API_KEY не найден")
    return OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=os.getenv("OPENROUTER_API_KEY"),
        timeout=60.0,
        max_retries=0,
    )


def _extract_json(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def run_editor(
    payload: EditorInput,
    client: OpenAI | None = None,
) -> EditorOutput:
    """Проверить черновик и вернуть вердикт."""
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    active = client or _build_client()
    model_input = payload.model_dump()
    last_error: Exception | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        messages = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(model_input, ensure_ascii=False),
            },
        ]
        if attempt > 1:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Предыдущий ответ был пустым или невалидным. "
                        "Верни строго JSON по схеме, без пояснений."
                    ),
                }
            )
        response = active.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.1,
            max_tokens=4000,
            response_format={"type": "json_object"},
        )
        record_response("editor", response, model=MODEL)
        raw = _extract_json(response.choices[0].message.content or "")

        try:
            return EditorOutput.model_validate_json(raw)
        except ValidationError as exc:
            last_error = exc

    raise EditorError(
        f"Editor не выдал валидный вердикт: {last_error}"
    ) from last_error
