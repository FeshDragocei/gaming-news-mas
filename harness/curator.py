"""Запуск Curator через OpenRouter."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from openai import OpenAI
from pydantic import ValidationError

from core.usage import record_response

from .curator_schema import Candidate, CuratorOutput

MODEL = "deepseek/deepseek-v4.1-flash-1017"
MAX_ATTEMPTS = 3
RETRY_DELAY = 2  # секунды, умножается на номер попытки
PROMPT_PATH = Path(__file__).with_name("curator.md")


class CuratorError(RuntimeError):
    """Ошибка Curator: невалидный ответ или нарушение контракта."""


def _build_client() -> OpenAI:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise CuratorError("OPENROUTER_API_KEY is not set")
    return OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        timeout=60.0,
        max_retries=0,
    )


def _extract_json(raw: str) -> str:
    """Снимает markdown-обёртку, если модель вернула ```json ... ```."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    return text


def run_curator(
    candidates: list[Candidate],
    max_posts: int = 10,
    client: OpenAI | None = None,
) -> CuratorOutput:
    """Отбирает новости для публикации.

    Args:
        candidates: кандидаты от Hunter.
        max_posts: максимальное число постов в день.
        client: OpenAI-совместимый клиент (для тестов).

    Returns:
        Валидированный CuratorOutput.

    Raises:
        CuratorError: если ответ невалиден или нарушает контракт.
    """
    if not candidates:
        return CuratorOutput()

    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    payload = {
        "max_posts": max_posts,
        "candidates": [c.model_dump() for c in candidates],
    }
    active_client = client or _build_client()

    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = active_client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0.2,
            max_tokens=8000,
            response_format={"type": "json_object"},
        )
        record_response("curator", response, model=MODEL)
        choice = response.choices[0]
        raw = _extract_json(choice.message.content or "")

        if not raw:
            last_error = CuratorError(
                "empty response "
                f"(finish_reason={choice.finish_reason}, model={response.model})"
            )
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_DELAY * attempt)
                continue
            raise last_error

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            last_error = CuratorError(
                f"invalid JSON: {exc}; raw={raw[:200]!r}"
            )
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_DELAY * attempt)
                continue
            raise last_error from exc

        try:
            output = CuratorOutput.model_validate(data)
        except ValidationError as exc:
            last_error = CuratorError(f"schema validation failed: {exc}")
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_DELAY * attempt)
                continue
            raise last_error from exc

        _validate_contract(output, candidates, max_posts)
        return output

    raise last_error or CuratorError("unknown Curator error")


def _validate_contract(
    output: CuratorOutput,
    candidates: list[Candidate],
    max_posts: int,
) -> None:
    """Проверяет, что Curator не выдумал id и не превысил лимиты."""
    known = {c.id for c in candidates}
    selected_ids = [s.candidate_id for s in output.selected]

    if len(selected_ids) > max_posts:
        raise CuratorError(
            f"selected={len(selected_ids)} exceeds max_posts={max_posts}"
        )
    if len(set(selected_ids)) != len(selected_ids):
        raise CuratorError("duplicate candidate_id in selected")

    unknown = [cid for cid in selected_ids if cid not in known]
    if unknown:
        raise CuratorError(f"unknown candidate_id in selected: {unknown}")

    ranks = [s.rank for s in output.selected]
    if len(set(ranks)) != len(ranks):
        raise CuratorError("duplicate rank in selected")

    unknown_backlog = [cid for cid in output.backlog if cid not in known]
    if unknown_backlog:
        raise CuratorError(f"unknown candidate_id in backlog: {unknown_backlog}")
