"""Запуск Writer через OpenRouter."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from openai import OpenAI
from pydantic import ValidationError

from core.usage import record_response

from harness.writer_schema import WriterInput, WriterOutput

MODEL = "openai/gpt-4o-mini"
MAX_ATTEMPTS = 2
PROMPT_PATH = Path(__file__).with_name("writer.md")

EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF]"
)
HASHTAG_RE = re.compile(r"(?<!\w)#[A-Za-zА-Яа-я0-9_]+")


class WriterError(RuntimeError):
    """Ошибка Writer."""


class WriterStyleError(WriterError):
    """Текст не соответствует стайлгайду."""


def _build_client() -> OpenAI:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise WriterError("OPENROUTER_API_KEY is not set")
    return OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        timeout=60.0,
        max_retries=0,
    )


def _extract_json(raw: str) -> str:
    """Снять markdown-обёртку, если модель вернула ```json ... ```."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.startswith("json"):
            text = text[4:].strip()
    return text


def run_writer(
    payload: WriterInput,
    client: OpenAI | None = None,
    feedback: str | None = None,
) -> WriterOutput:
    """Сгенерировать заголовок и тело поста.

    Args:
        payload: новость и текст статьи.
        client: OpenAI-совместимый клиент (для тестов).

    Returns:
        WriterOutput с заголовком и телом.
    """
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    active = client or _build_client()
    model_input = {
        "title": payload.title,
        "source": payload.source,
        "category": payload.category,
        "reason": payload.reason,
        "article_text": payload.article_text,
    }

    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(model_input, ensure_ascii=False)},
        ]
        if feedback:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Редактор отклонил предыдущую версию. "
                        f"Замечания: {feedback}. Перепиши с учётом замечаний."
                    ),
                }
            )
        if last_error is not None:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Предыдущая попытка нарушила требования: "
                        f"{last_error}. Исправь и верни новый JSON."
                    ),
                }
            )

        response = active.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.4,
            max_tokens=1200,
            response_format={"type": "json_object"},
        )
        record_response("writer", response, model=MODEL)
        raw = _extract_json(response.choices[0].message.content or "")

        try:
            output = WriterOutput.model_validate_json(raw)
            validate_style(output)
            return output
        except (ValidationError, ValueError, WriterStyleError) as exc:
            last_error = exc

    raise WriterError(
        f"Writer failed after {MAX_ATTEMPTS} attempts: {last_error}"
    ) from last_error


def validate_style(output: WriterOutput) -> None:
    """Проверить заголовок и тело по правилам канала."""
    headline = output.headline.strip()
    body = output.body.strip()

    if not headline or not body:
        raise WriterStyleError("empty headline or body")
    if len(headline) > 120:
        raise WriterStyleError(f"headline too long: {len(headline)}")
    if not (300 <= len(body) <= 1000):
        raise WriterStyleError(f"body length out of range: {len(body)}")

    text = headline + "\n" + body
    if EMOJI_RE.search(text):
        raise WriterStyleError("emoji not allowed")
    if HASHTAG_RE.search(text):
        raise WriterStyleError("hashtags not allowed")
