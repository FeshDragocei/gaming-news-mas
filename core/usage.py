"""Учёт токенов и стоимости вызовов LLM.

Пишет JSONL-файл `state/usage.jsonl`: одна строка — один вызов модели.
Файл читается скриптом `scripts/usage_report.py` и планировщиком.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT_DIR / "state" / "usage.jsonl"
DEFAULT_PRICES_PATH = ROOT_DIR / "config" / "prices.json"

# Цены за 1M токенов: (вход, выход), USD.
# Можно переопределить в config/prices.json.
DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    "deepseek/deepseek-v4.1-flash-1017": (0.03, 0.20),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "anthropic/claude-sonnet-5.5": (2.00, 10.00),
    "anthropic/claude-haiku-5.5": (0.10, 0.50),
}


class UsageEntry(BaseModel):
    """Один вызов LLM."""

    ts: str
    stage: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


def _as_pair(value: Any) -> tuple[float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        try:
            return float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
    if isinstance(value, dict):
        try:
            return float(value["input"]), float(value["output"])
        except (KeyError, TypeError, ValueError):
            return None
    return None


def load_prices(path: Path | None = None) -> dict[str, tuple[float, float]]:
    """Читает цены из JSON, поверх значений по умолчанию."""
    prices = dict(DEFAULT_PRICES)
    target = path or DEFAULT_PRICES_PATH
    if not target.exists():
        return prices
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return prices
    if not isinstance(raw, dict):
        return prices
    for model, value in raw.items():
        pair = _as_pair(value)
        if pair is not None:
            prices[str(model)] = pair
    return prices


def _int_attr(obj: Any, *names: str) -> int:
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
    return 0


def extract_usage(response: Any) -> tuple[int, int]:
    """Достаёт (input_tokens, output_tokens) из ответа OpenAI-совместимого API."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0
    return (
        _int_attr(usage, "prompt_tokens", "input_tokens"),
        _int_attr(usage, "completion_tokens", "output_tokens"),
    )


def estimate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    prices: dict[str, tuple[float, float]] | None = None,
) -> float:
    """Стоимость вызова в USD. Неизвестная модель — 0."""
    table = prices or load_prices()
    pair = table.get(model)
    if pair is None:
        return 0.0
    input_price, output_price = pair
    return round(
        (input_tokens / 1_000_000) * input_price
        + (output_tokens / 1_000_000) * output_price,
        6,
    )


def record_response(
    stage: str,
    response: Any,
    *,
    model: str | None = None,
    path: Path | None = None,
    prices: dict[str, tuple[float, float]] | None = None,
) -> UsageEntry | None:
    """Записывает usage из ответа. Best-effort: никогда не бросает."""
    try:
        input_tokens, output_tokens = extract_usage(response)
        if input_tokens == 0 and output_tokens == 0:
            return None
        model_name = model or getattr(response, "model", None) or "unknown"
        entry = UsageEntry(
            ts=datetime.now(timezone.utc).isoformat(),
            stage=stage,
            model=str(model_name),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=estimate_cost(
                str(model_name), input_tokens, output_tokens, prices
            ),
        )
        target = path or DEFAULT_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(entry.model_dump_json() + "\n")
        return entry
    except Exception:  # noqa: BLE001 - учёт не должен ломать пайплайн
        return None


def read_entries(path: Path | None = None) -> list[UsageEntry]:
    """Читает все записи, пропуская битые строки."""
    target = path or DEFAULT_PATH
    if not target.exists():
        return []
    entries: list[UsageEntry] = []
    try:
        for line in target.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(UsageEntry.model_validate_json(line))
            except Exception:  # noqa: BLE001
                continue
    except OSError:
        return []
    return entries


def _parse_ts(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def summary(
    path: Path | None = None,
    *,
    tz: str = "UTC",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Сводка за текущие сутки в указанной таймзоне."""
    zone = ZoneInfo(tz)
    current = (now or datetime.now(timezone.utc)).astimezone(zone)
    day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_utc = day_start.astimezone(timezone.utc)

    total_in = 0
    total_out = 0
    total_cost = 0.0
    calls = 0
    by_model: dict[str, dict[str, float]] = {}
    by_stage: dict[str, dict[str, float]] = {}

    for entry in read_entries(path):
        moment = _parse_ts(entry.ts)
        if moment is None or moment < day_start_utc:
            continue
        calls += 1
        total_in += entry.input_tokens
        total_out += entry.output_tokens
        total_cost += entry.cost_usd
        model_stats = by_model.setdefault(
            entry.model, {"calls": 0, "input": 0, "output": 0, "cost": 0.0}
        )
        model_stats["calls"] += 1
        model_stats["input"] += entry.input_tokens
        model_stats["output"] += entry.output_tokens
        model_stats["cost"] += entry.cost_usd
        stage_stats = by_stage.setdefault(
            entry.stage, {"calls": 0, "input": 0, "output": 0, "cost": 0.0}
        )
        stage_stats["calls"] += 1
        stage_stats["input"] += entry.input_tokens
        stage_stats["output"] += entry.output_tokens
        stage_stats["cost"] += entry.cost_usd

    return {
        "date": day_start.date().isoformat(),
        "timezone": tz,
        "calls": calls,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cost_usd": round(total_cost, 6),
        "by_model": by_model,
        "by_stage": by_stage,
    }


def prune(
    path: Path | None = None,
    *,
    days: int = 30,
    now: datetime | None = None,
) -> int:
    """Удаляет записи старше N дней. Возвращает число удалённых строк."""
    target = path or DEFAULT_PATH
    if not target.exists():
        return 0
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    kept: list[str] = []
    removed = 0
    for line in target.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            entry = UsageEntry.model_validate_json(stripped)
        except Exception:  # noqa: BLE001
            removed += 1
            continue
        moment = _parse_ts(entry.ts)
        if moment is None or moment < cutoff:
            removed += 1
            continue
        kept.append(entry.model_dump_json())
    target.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return removed
