"""Тесты учёта токенов."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

from core.usage import (
    UsageEntry,
    estimate_cost,
    prune,
    read_entries,
    record_response,
    summary,
)

PRICES = {"openai/gpt-4o-mini": (0.15, 0.60)}


def make_response(
    prompt: int = 1000,
    completion: int = 500,
    model: str = "openai/gpt-4o-mini",
) -> SimpleNamespace:
    return SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=prompt,
            completion_tokens=completion,
        ),
        model=model,
    )


def test_estimate_cost():
    cost = estimate_cost(
        "openai/gpt-4o-mini", 1000, 500, PRICES
    )
    assert cost == round(1000 / 1_000_000 * 0.15 + 500 / 1_000_000 * 0.60, 6)


def test_record_response_writes_jsonl(tmp_path):
    path = tmp_path / "usage.jsonl"
    entry = record_response(
        "curator", make_response(), path=path, prices=PRICES
    )
    assert entry is not None
    assert entry.input_tokens == 1000
    assert entry.output_tokens == 500
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["stage"] == "curator"
    assert parsed["model"] == "openai/gpt-4o-mini"


def test_missing_usage_returns_none(tmp_path):
    response = SimpleNamespace(choices=[], model="x")
    assert (
        record_response("writer", response, path=tmp_path / "u.jsonl")
        is None
    )


def test_read_entries_skips_broken_lines(tmp_path):
    path = tmp_path / "usage.jsonl"
    path.write_text(
        '{"ts":"2026-01-01T00:00:00+00:00","stage":"x",'
        '"model":"m","input_tokens":1,"output_tokens":2,"cost_usd":0.1}\n'
        "not json\n",
        encoding="utf-8",
    )
    entries = read_entries(path)
    assert len(entries) == 1
    assert entries[0].model == "m"


def test_summary_counts_today(tmp_path):
    path = tmp_path / "usage.jsonl"
    record_response(
        "writer", make_response(), path=path, prices=PRICES
    )
    report = summary(
        path, tz="UTC", now=datetime.now(timezone.utc)
    )
    assert report["calls"] == 1
    assert report["input_tokens"] == 1000
    assert report["output_tokens"] == 500
    assert report["by_model"]["openai/gpt-4o-mini"]["calls"] == 1
    assert report["by_stage"]["writer"]["calls"] == 1


def test_prune_removes_old_entries(tmp_path):
    path = tmp_path / "usage.jsonl"
    old = UsageEntry(
        ts="2020-01-01T00:00:00+00:00",
        stage="old",
        model="m",
        input_tokens=1,
        output_tokens=1,
        cost_usd=0.1,
    )
    fresh = UsageEntry(
        ts=datetime.now(timezone.utc).isoformat(),
        stage="new",
        model="m",
        input_tokens=1,
        output_tokens=1,
        cost_usd=0.1,
    )
    path.write_text(
        old.model_dump_json() + "\n" + fresh.model_dump_json() + "\n",
        encoding="utf-8",
    )
    removed = prune(path, days=30)
    assert removed == 1
    remaining = read_entries(path)
    assert len(remaining) == 1
    assert remaining[0].stage == "new"
