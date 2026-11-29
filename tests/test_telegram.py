"""Тесты Telegram-клиента без реальной сети."""
import httpx
import pytest

from core.telegram import TelegramClient, TelegramError


def make_client(handler, sleeps=None) -> TelegramClient:
    return TelegramClient(
        "token",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=(sleeps.append if sleeps is not None else lambda _: None),
    )


def test_send_message_returns_result():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/sendMessage")
        return httpx.Response(
            200, json={"ok": True, "result": {"message_id": 42}}
        )

    client = make_client(handler)
    result = client.send_message("123", "hello")
    assert result["message_id"] == 42


def test_429_retries_with_retry_after():
    calls = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "description": "Too Many Requests",
                    "parameters": {"retry_after": 1},
                },
            )
        return httpx.Response(
            200, json={"ok": True, "result": {"message_id": 1}}
        )

    client = make_client(handler, sleeps)
    result = client.send_message("123", "hello")
    assert result["message_id"] == 1
    assert sleeps == [1.0]


def test_401_raises_without_retry():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            401, json={"ok": False, "description": "Unauthorized"}
        )

    client = make_client(handler)
    with pytest.raises(TelegramError):
        client.send_message("123", "hello")
    assert calls["count"] == 1
