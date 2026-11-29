"""Heartbeat-файлы и проверка живости компонентов."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Heartbeat:
    """Пишет state/heartbeat_<component>.json и опционально пингует healthchecks.io."""

    def __init__(
        self,
        *,
        path: Path,
        component: str,
        healthcheck_url: str = "",
        clock: Any | None = None,
        ping_interval_seconds: int = 300,
    ) -> None:
        self.path = path
        self.component = component
        self.healthcheck_url = healthcheck_url.strip()
        self.clock = clock or _utc_now
        self.ping_interval_seconds = max(0, ping_interval_seconds)
        self._last_ping: datetime | None = None

    def beat(self, status: str = "ok", **extra: Any) -> dict[str, Any]:
        payload = {
            "component": self.component,
            "status": status,
            "pid": os.getpid(),
            "updated_at": self.clock().isoformat(),
            **extra,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)
        except OSError:
            pass
        self._ping(status)
        return payload

    def _ping(self, status: str) -> None:
        if not self.healthcheck_url:
            return
        now = self.clock()
        if (
            self._last_ping is not None
            and (now - self._last_ping).total_seconds()
            < self.ping_interval_seconds
        ):
            return
        self._last_ping = now
        try:
            import httpx

            target = self.healthcheck_url
            if status != "ok":
                target = target.rstrip("/") + "/fail"
            httpx.get(target, timeout=5.0)
        except Exception:  # noqa: BLE001 - пинг не должен ломать процесс
            pass


def read_heartbeat(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def heartbeat_status(
    state_dir: Path,
    *,
    max_age_seconds: int = 600,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Собирает статус всех heartbeat_*.json в state_dir."""
    current = now or _utc_now()
    components: dict[str, Any] = {}
    all_ok = True
    for path in sorted(state_dir.glob("heartbeat_*.json")):
        data = read_heartbeat(path)
        if data is None:
            all_ok = False
            components[path.stem] = {"status": "invalid"}
            continue
        updated = data.get("updated_at")
        age: float | None = None
        fresh = False
        if isinstance(updated, str):
            try:
                moment = datetime.fromisoformat(updated)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=timezone.utc)
                age = (current - moment).total_seconds()
                fresh = age <= max_age_seconds
            except ValueError:
                pass
        status = data.get("status", "unknown")
        if not fresh or status not in ("ok", "starting", "skipped"):
            all_ok = False
        components[data.get("component", path.stem)] = {
            **data,
            "age_seconds": None if age is None else round(age, 1),
            "fresh": fresh,
        }
    return {
        "ok": all_ok and bool(components),
        "checked_at": current.isoformat(),
        "max_age_seconds": max_age_seconds,
        "components": components,
    }
