"""Тесты heartbeat и healthcheck."""
import json
from datetime import datetime, timedelta, timezone

from core.health import Heartbeat, heartbeat_status

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_heartbeat_writes_payload(tmp_path):
    path = tmp_path / "heartbeat_scheduler.json"
    heartbeat = Heartbeat(
        path=path, component="scheduler", clock=lambda: NOW
    )
    heartbeat.beat("ok", queue={"pending": 1})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["component"] == "scheduler"
    assert data["status"] == "ok"
    assert data["queue"] == {"pending": 1}


def test_status_ok_when_fresh(tmp_path):
    heartbeat = Heartbeat(
        path=tmp_path / "heartbeat_scheduler.json",
        component="scheduler",
        clock=lambda: NOW,
    )
    heartbeat.beat("ok")
    status = heartbeat_status(
        tmp_path, max_age_seconds=600, now=NOW
    )
    assert status["ok"] is True
    assert "scheduler" in status["components"]


def test_status_stale(tmp_path):
    heartbeat = Heartbeat(
        path=tmp_path / "heartbeat_scheduler.json",
        component="scheduler",
        clock=lambda: NOW - timedelta(hours=1),
    )
    heartbeat.beat("ok")
    status = heartbeat_status(
        tmp_path, max_age_seconds=600, now=NOW
    )
    assert status["ok"] is False


def test_stopped_is_not_healthy(tmp_path):
    heartbeat = Heartbeat(
        path=tmp_path / "heartbeat_scheduler.json",
        component="scheduler",
        clock=lambda: NOW,
    )
    heartbeat.beat("stopped")
    status = heartbeat_status(
        tmp_path, max_age_seconds=600, now=NOW
    )
    assert status["ok"] is False


def test_empty_state_is_not_healthy(tmp_path):
    status = heartbeat_status(tmp_path, now=NOW)
    assert status["ok"] is False
