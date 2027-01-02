"""Lightweight async Telegram notifier (safe no-op when TELEGRAM_BOT_TOKEN/CHAT_ID unset)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from xauusd_trading.config import Settings

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """Sends concise trade, circuit-breaker, and desk-fired alerts via Telegram Bot API."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        bot_token: str | None = None,
        chat_id: str | None = None,
        timeout_seconds: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.bot_token = (
            bot_token if bot_token is not None else (settings.telegram_bot_token if settings else None)
        )
        self.chat_id = (
            chat_id if chat_id is not None else (settings.telegram_chat_id if settings else None)
        )
        self.bot_token = (self.bot_token or "").strip() or None
        self.chat_id = (self.chat_id or "").strip() or None
        self.enabled = bool(self.bot_token and self.chat_id)
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self.recent_alerts: list[dict[str, Any]] = []
        self._max_history = 50
        self.last_error: str | None = None

    def _record(self, category: str, text: str, delivered: bool) -> None:
        self.recent_alerts.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "category": category,
                "delivered": delivered,
                "message": text,
            }
        )
        if len(self.recent_alerts) > self._max_history:
            self.recent_alerts = self.recent_alerts[-self._max_history :]

    def _redact(self, msg: str) -> str:
        if self.bot_token and self.bot_token in msg:
            return msg.replace(self.bot_token, "***")
        return msg

    async def send_message(self, text: str, *, category: str = "INFO") -> bool:
        """Deliver a Telegram text message; safely no-op when unconfigured."""
        if not self.enabled or not self.bot_token or not self.chat_id:
            self._record(category, text, delivered=False)
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {"chat_id": self.chat_id, "text": text}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
            self.last_error = None
            self._record(category, text, delivered=True)
            return True
        except Exception as exc:
            safe_err = self._redact(str(exc))
            self.last_error = safe_err
            logger.warning("Telegram alert failed (%s): %s", category, safe_err)
            self._record(category, text, delivered=False)
            return False

    async def send_trade_alert(
        self,
        *,
        symbol: str,
        action: str,
        lot_size: float,
        entry: float,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        mode: str = "dry-run",
    ) -> bool:
        text = (
            f"TRADE [{mode.upper()}] {symbol} {action} {lot_size:.2f} lots @ {entry:.2f}"
            f"{f' | SL {stop_loss:.2f}' if stop_loss is not None else ''}"
            f"{f' | TP {take_profit:.2f}' if take_profit is not None else ''}"
        )
        return await self.send_message(text, category="TRADE")

    async def send_circuit_breaker_alert(self, *, reason: str, utc_day: str) -> bool:
        text = f"CIRCUIT BREAKER [{utc_day}]: {reason} Trading halted until 00:00 UTC."
        return await self.send_message(text, category="CIRCUIT_BREAKER")

    @staticmethod
    def format_fired_message(
        *,
        role: str,
        direction: str,
        entry: float,
        exit_price: float,
        realized_pnl: float,
        paper_equity: float,
    ) -> str:
        loss_abs = abs(realized_pnl)
        return (
            f"🚨 FIRED: {role} lost their job on ZEC 75x ({direction}) | "
            f"Entry: {entry:.4f} -> Exit: {exit_price:.4f} | "
            f"PnL: -${loss_abs:.2f} | Paper Equity: ${paper_equity:.2f}"
        )

    async def send_fired_alert(
        self,
        *,
        role: str,
        direction: str,
        entry: float,
        exit_price: float,
        realized_pnl: float,
        paper_equity: float,
    ) -> bool:
        msg = self.format_fired_message(
            role=role,
            direction=direction,
            entry=entry,
            exit_price=exit_price,
            realized_pnl=realized_pnl,
            paper_equity=paper_equity,
        )
        return await self.send_message(msg, category="FIRED")

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "recent_count": len(self.recent_alerts),
            "last_error": self.last_error,
        }
