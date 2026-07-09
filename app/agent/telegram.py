"""Telegram Bot API client using sendRichMessage (Bot API 10.1)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import Settings
from app.models import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichMessage,
    SendRichMessageRequest,
)

logger = logging.getLogger(__name__)


class TelegramError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def source_button_markup(source_url: str) -> InlineKeyboardMarkup:
    """Inline keyboard with a single Source 🔗 URL button."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Source 🔗", url=source_url)],
        ]
    )


class TelegramClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}"
        self._last_send = 0.0

    def _throttle(self) -> None:
        delay = self.settings.telegram_delay_seconds
        elapsed = time.monotonic() - self._last_send
        if elapsed < delay:
            time.sleep(delay - elapsed)

    def send_rich_message(
        self,
        markdown: str,
        *,
        chat_id: str | int | None = None,
        source_url: str | None = None,
    ) -> int | None:
        """
        Send a rich message via sendRichMessage.
        Optionally attach a Source 🔗 inline button.
        Returns telegram message_id when available.
        """
        if self.settings.dry_run:
            logger.info(
                "[DRY_RUN] Would send rich message (%d chars) source=%s",
                len(markdown),
                source_url,
            )
            return None

        target = chat_id if chat_id is not None else self.settings.telegram_chat_id
        resolved: str | int = target
        if isinstance(target, str) and target.lstrip("-").isdigit():
            resolved = int(target)

        markup = source_button_markup(source_url) if source_url else None
        request = SendRichMessageRequest(
            chat_id=resolved,
            rich_message=InputRichMessage(markdown=markdown),
            disable_notification=False,
            reply_markup=markup,
        )

        return self._send_with_retry(request, markdown, resolved, source_url)

    @retry(
        retry=retry_if_exception_type(TelegramError),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def _send_with_retry(
        self,
        request: SendRichMessageRequest,
        markdown: str,
        resolved: str | int,
        source_url: str | None,
    ) -> int | None:
        self._throttle()
        payload = request.model_dump(exclude_none=True)
        url = f"{self.base_url}/sendRichMessage"

        with httpx.Client(timeout=self.settings.http_timeout_seconds) as client:
            try:
                response = client.post(url, json=payload)
            except httpx.HTTPError as exc:
                raise TelegramError(f"HTTP error: {exc}") from exc

            self._last_send = time.monotonic()

            if response.status_code == 429:
                raise TelegramError("rate limited", status_code=429)

            data: dict[str, Any]
            try:
                data = response.json()
            except Exception as exc:
                raise RuntimeError(f"Invalid JSON response: {exc}") from exc

            if not data.get("ok"):
                desc = data.get("description", response.text)
                if "not found" in str(desc).lower() or response.status_code == 404:
                    logger.warning(
                        "sendRichMessage unavailable (%s); falling back to sendMessage",
                        desc,
                    )
                    return self._send_message_html_fallback(
                        markdown, resolved, source_url
                    )
                raise RuntimeError(f"Telegram API error: {desc}")

            result = data.get("result") or {}
            message_id = result.get("message_id")
            logger.info("Posted Telegram message_id=%s", message_id)
            return int(message_id) if message_id is not None else None

    def _send_message_html_fallback(
        self,
        markdown: str,
        chat_id: str | int,
        source_url: str | None,
    ) -> int | None:
        import html as html_lib

        body = html_lib.escape(markdown)
        text = f"<pre>{body[:4000]}</pre>"
        url = f"{self.base_url}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        }
        if source_url:
            payload["reply_markup"] = source_button_markup(source_url).model_dump()

        with httpx.Client(timeout=self.settings.http_timeout_seconds) as client:
            response = client.post(url, json=payload)
            self._last_send = time.monotonic()
            data = response.json()
            if not data.get("ok"):
                raise TelegramError(
                    f"sendMessage fallback failed: {data.get('description')}"
                )
            mid = (data.get("result") or {}).get("message_id")
            return int(mid) if mid is not None else None
