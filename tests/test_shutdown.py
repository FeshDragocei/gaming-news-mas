"""Тесты graceful shutdown."""
from core.shutdown import DEFAULT_FLAG, ROOT_DIR, ShutdownFlag


def test_shutdown_flag_roundtrip(tmp_path):
    flag = ShutdownFlag(tmp_path / "shutdown.flag")
    assert flag.is_set() is False
    flag.request("test")
    assert flag.is_set() is True
    assert flag.reason() == "test"
    flag.clear()
    assert flag.is_set() is False


def test_shutdown_flag_default(monkeypatch):
    monkeypatch.delenv("SHUTDOWN_FLAG", raising=False)
    assert ShutdownFlag().path == DEFAULT_FLAG


def test_shutdown_flag_env_absolute(tmp_path, monkeypatch):
    target = tmp_path / "custom.flag"
    monkeypatch.setenv("SHUTDOWN_FLAG", str(target))
    flag = ShutdownFlag()
    assert flag.path == target

    flag.request("vps")
    assert flag.is_set() is True


def test_shutdown_flag_env_relative(monkeypatch):
    monkeypatch.setenv("SHUTDOWN_FLAG", "state/shutdown_scheduler.flag")
    assert ShutdownFlag().path == ROOT_DIR / "state" / "shutdown_scheduler.flag"
