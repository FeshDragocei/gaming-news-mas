"""Тесты алертов."""
from datetime import datetime, timezone

from core.alerts import AlertManager

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


class FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send_message(self, chat_id: str, text: str) -> dict:
        self.sent.append((chat_id, text))
        return {}


def make_manager(tmp_path, telegram=None, **kwargs) -> AlertManager:
    return AlertManager(
        name="scheduler",
        state_path=tmp_path / "alerts.json",
        telegram=telegram,
        chat_id="123",
        clock=lambda: NOW,
        **kwargs,
    )


def test_alert_after_threshold(tmp_path):
    telegram = FakeTelegram()
    manager = make_manager(
        tmp_path, telegram=telegram, threshold=2, cooldown_minutes=0
    )
    assert manager.record_failure("boom") is False
    assert manager.record_failure("boom2") is True
    assert len(telegram.sent) == 1
    assert "boom2" in telegram.sent[0][1]


def test_cooldown_blocks_duplicate(tmp_path):
    telegram = FakeTelegram()
    manager = make_manager(
        tmp_path, telegram=telegram, threshold=2, cooldown_minutes=60
    )
    manager.record_failure("a")
    manager.record_failure("b")
    assert len(telegram.sent) == 1
    assert manager.record_failure("c") is False
    assert len(telegram.sent) == 1


def test_recovery_after_failures(tmp_path):
    telegram = FakeTelegram()
    manager = make_manager(
        tmp_path, telegram=telegram, threshold=2, cooldown_minutes=0
    )
    manager.record_failure("a")
    manager.record_failure("b")
    assert manager.record_success() is True
    assert len(telegram.sent) == 2
    assert "восстановлено" in telegram.sent[1][1]


def test_no_telegram_does_not_send(tmp_path):
    manager = make_manager(
        tmp_path, telegram=None, threshold=2, cooldown_minutes=0
    )
    assert manager.record_failure("a") is False
    assert manager.record_failure("b") is False
    assert (tmp_path / "alerts.json").exists()
