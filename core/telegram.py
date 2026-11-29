"""Минимальный клиент Telegram Bot API на httpx."""
from __future__ import annotations

import json
import time
from typing import Any, Callable

import httpx


class TelegramError(RuntimeError):
    """Ошибка Telegram API."""

    def __init__(
        self,
        method: str,
        description: str,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(f"{method}: {description}")
        self.method = method
        self.description = description
        self.status_code = status_code
        self.retry_after = retry_after


class TelegramClient:
    """Обёртка над sendMessage/sendPhoto/getUpdates с retry."""

    def __init__(
        self,
        token: str,
        client: httpx.Client | None = None,
        base_url: str = "https://api.telegram.org",
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        if not token:
            raise TelegramError("init", "TELEGRAM_BOT_TOKEN пуст")
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(
            timeout=40.0,
            follow_redirects=True,
        )
        self.sleep = sleep
        self.max_retries = max_retries

    def _url(self, method: str) -> str:
        return f"{self.base_url}/bot{self.token}/{method}"

    def call(
        self,
        method: str,
        data: dict | None = None,
        files: dict | None = None,
        timeout: float | None = None,
    ) -> Any:
        last: TelegramError | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self.client.post(
                    self._url(method),
                    data=data or {},
                    files=files,
                    timeout=timeout,
                )
            except httpx.HTTPError as exc:
                last = TelegramError(method, f"network: {exc}")
                if attempt < self.max_retries:
                    self.sleep(2 ** (attempt - 1))
                    continue
                raise last from exc

            try:
                payload = response.json()
            except ValueError:
                payload = {
                    "ok": False,
                    "description": response.text[:300],
                }

            if response.status_code == 200 and payload.get("ok"):
                return payload.get("result")

            description = str(payload.get("description", "unknown error"))
            retry_after = (payload.get("parameters") or {}).get(
                "retry_after"
            )
            if response.status_code == 429 or response.status_code >= 500:
                last = TelegramError(
                    method,
                    description,
                    response.status_code,
                    retry_after,
                )
                if attempt < self.max_retries:
                    delay = min(
                        float(retry_after or (2 ** attempt)),
                        30.0,
                    )
                    self.sleep(delay)
                    continue
                raise last

            raise TelegramError(
                method,
                description,
                response.status_code,
                retry_after,
            )

        raise last or TelegramError(method, "unknown error")

    def send_message(
        self,
        chat_id: str,
        text: str,
        reply_markup: dict | None = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> dict:
        data: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": "true"
            if disable_web_page_preview
            else "false",
        }
        if reply_markup:
            data["reply_markup"] = json.dumps(
                reply_markup, ensure_ascii=False
            )
        return self.call("sendMessage", data)

    def send_photo(
        self,
        chat_id: str,
        photo: bytes,
        filename: str,
        caption: str,
        reply_markup: dict | None = None,
        parse_mode: str = "HTML",
    ) -> dict:
        data: dict[str, Any] = {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": parse_mode,
        }
        if reply_markup:
            data["reply_markup"] = json.dumps(
                reply_markup, ensure_ascii=False
            )
        files = {"photo": (filename, photo, "image/jpeg")}
        return self.call("sendPhoto", data, files)

    def edit_message_reply_markup(
        self,
        chat_id: str,
        message_id: int,
        reply_markup: dict | None = None,
    ) -> dict:
        data: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
        }
        if reply_markup is not None:
            data["reply_markup"] = json.dumps(
                reply_markup, ensure_ascii=False
            )
        return self.call("editMessageReplyMarkup", data)

    def answer_callback_query(
        self,
        callback_query_id: str,
        text: str | None = None,
    ) -> bool:
        data: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            data["text"] = text
        return self.call("answerCallbackQuery", data)

    def get_updates(
        self,
        offset: int | None = None,
        timeout: int = 25,
        allowed_updates: list[str] | None = None,
    ) -> list[dict]:
        data: dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            data["offset"] = offset
        if allowed_updates is not None:
            data["allowed_updates"] = json.dumps(allowed_updates)
        return self.call("getUpdates", data, timeout=timeout + 10)
