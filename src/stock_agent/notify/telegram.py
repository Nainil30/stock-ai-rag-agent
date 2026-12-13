"""Telegram notifications and commands (free: create a bot with @BotFather).

* ``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_CHAT_ID`` live in ``.env`` (gitignored). The token is never
  logged or printed.
* Outbound: daily-run results, orders waiting for approval, the Friday summary, target drift.
* Inbound (``stock-agent telegram listen``): commands are accepted **only from TELEGRAM_CHAT_ID**;
  every other chat is ignored. Approvals from Telegram mark paper orders approved exactly like the
  CLI does. Nothing here can place a real trade (P2).
* ``SHOW_AMOUNTS=false`` replaces dollar amounts with ``•••`` (weights still shown).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

import requests

from stock_agent.config import Settings
from stock_agent.logging import get_logger

log = get_logger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"
MAX_LEN = 3900
MONEY = re.compile(r"\$\s?-?[\d,]+(?:\.\d+)?")


class TelegramNotConfigured(RuntimeError):  # noqa: N818
    pass


def redact(text: str, show_amounts: bool) -> str:
    return text if show_amounts else MONEY.sub("$•••", text)


class Telegram:
    def __init__(self, settings: Settings, session: Any = None) -> None:
        if settings.telegram_bot_token is None or not settings.telegram_chat_id:
            raise TelegramNotConfigured("set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env")
        self._token = settings.telegram_bot_token.get_secret_value()
        self.chat_id = str(settings.telegram_chat_id)
        self.show_amounts = settings.show_amounts
        self.http = session or requests

    def _call(self, method: str, **params: Any) -> Any:
        url = API.format(token=self._token, method=method)
        try:
            r = self.http.post(url, json=params, timeout=40)
            data = r.json()
        except Exception as exc:
            raise RuntimeError(f"telegram {method} failed: {type(exc).__name__}") from None
        if not data.get("ok"):
            raise RuntimeError(f"telegram {method} error: {data.get('description', 'unknown')}")
        return data.get("result")

    def send(self, text: str) -> None:
        text = redact(text, self.show_amounts)
        for i in range(0, max(len(text), 1), MAX_LEN):
            self._call(
                "sendMessage",
                chat_id=self.chat_id,
                text=text[i : i + MAX_LEN],
                disable_web_page_preview=True,
            )

    def updates(self, offset: int | None, timeout: int = 30) -> list[dict[str, Any]]:
        res = self._call("getUpdates", offset=offset, timeout=timeout, allowed_updates=["message"])
        return list(res or [])

    def listen(self, handle: Callable[[str], str], stop_after: int | None = None) -> None:
        """Long-poll for commands from the configured chat only and reply with ``handle(text)``."""
        offset: int | None = None
        handled = 0
        while stop_after is None or handled < stop_after:
            try:
                batch = self.updates(offset)
            except RuntimeError as exc:
                log.warning("telegram poll failed", error=str(exc))
                time.sleep(5)
                continue
            for upd in batch:
                offset = int(upd["update_id"]) + 1
                msg = upd.get("message") or {}
                chat = str((msg.get("chat") or {}).get("id", ""))
                text = str(msg.get("text") or "").strip()
                if chat != self.chat_id:
                    log.warning("ignored telegram message from unknown chat", chat=chat)
                    continue
                if not text.startswith("/"):
                    continue
                try:
                    reply = handle(text)
                except Exception as exc:
                    reply = f"Error: {exc}"
                self.send(reply)
                handled += 1
            if stop_after is not None and not batch:
                break
