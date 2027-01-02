"""Unified daily circuit-breaker / kill-switch with clean 00:00 UTC reset (CloddsBot pattern)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict

from xauusd_trading.schemas import parse_iso_utc


class CircuitBreakerState(BaseModel):
    """Snapshot of the daily kill-switch state."""

    model_config = ConfigDict(extra="forbid")

    utc_day: str
    tripped: bool = False
    reason: str | None = None
    realized_pnl_usd: float = 0.0
    daily_loss_pct: float = 0.0
    max_daily_loss_pct: float = 3.0
    consecutive_losses: int = 0
    max_consecutive_losses: int = 4
    trades_recorded: int = 0
    last_reset_utc: str
    tripped_at_utc: str | None = None


class DailyCircuitBreaker:
    """Enforces daily max-loss & consecutive-loss halts with automatic 00:00 UTC reset."""

    def __init__(
        self,
        *,
        max_daily_loss_pct: float = 3.0,
        max_consecutive_losses: int = 4,
        reference_equity_usd: float = 100_000.0,
        now_utc: str | None = None,
    ) -> None:
        dt = parse_iso_utc(now_utc) if now_utc else datetime.now(timezone.utc)
        self.max_daily_loss_pct = float(max_daily_loss_pct)
        self.max_consecutive_losses = int(max_consecutive_losses)
        self.reference_equity_usd = float(reference_equity_usd)
        self._state = CircuitBreakerState(
            utc_day=dt.strftime("%Y-%m-%d"),
            max_daily_loss_pct=self.max_daily_loss_pct,
            max_consecutive_losses=self.max_consecutive_losses,
            last_reset_utc=dt.isoformat(),
        )

    def reset_if_new_utc_day(self, now_utc: str | None = None) -> bool:
        """Cleanly reset daily counters and kill-switch flag at 00:00 UTC rollover."""
        dt = parse_iso_utc(now_utc) if now_utc else datetime.now(timezone.utc)
        day_str = dt.strftime("%Y-%m-%d")
        if day_str != self._state.utc_day:
            self._state = CircuitBreakerState(
                utc_day=day_str,
                max_daily_loss_pct=self.max_daily_loss_pct,
                max_consecutive_losses=self.max_consecutive_losses,
                last_reset_utc=dt.isoformat(),
            )
            return True
        return False

    def trip(self, reason: str, *, now_utc: str | None = None) -> CircuitBreakerState:
        """Manually or automatically trip the daily kill-switch."""
        dt = parse_iso_utc(now_utc) if now_utc else datetime.now(timezone.utc)
        self.reset_if_new_utc_day(dt.isoformat())
        self._state = self._state.model_copy(
            update={
                "tripped": True,
                "reason": reason,
                "tripped_at_utc": self._state.tripped_at_utc or dt.isoformat(),
            }
        )
        return self._state

    def record_trade_result(
        self,
        realized_pnl_usd: float,
        *,
        account_equity_usd: float | None = None,
        now_utc: str | None = None,
    ) -> CircuitBreakerState:
        """Record a closed trade outcome and trip kill-switch if limits are breached."""
        dt = parse_iso_utc(now_utc) if now_utc else datetime.now(timezone.utc)
        self.reset_if_new_utc_day(dt.isoformat())

        eq = float(account_equity_usd) if account_equity_usd and account_equity_usd > 0 else self.reference_equity_usd
        new_pnl = round(self._state.realized_pnl_usd + realized_pnl_usd, 4)
        loss_pct = round(max(0.0, (-new_pnl / eq) * 100.0), 4) if eq > 0 else 0.0
        consec = self._state.consecutive_losses + 1 if realized_pnl_usd < 0 else 0

        tripped = self._state.tripped
        reason = self._state.reason
        tripped_at = self._state.tripped_at_utc
        if not tripped and loss_pct >= self.max_daily_loss_pct:
            tripped = True
            reason = f"Daily max-loss limit hit ({loss_pct:.2f}% >= {self.max_daily_loss_pct:.2f}%)."
            tripped_at = dt.isoformat()
        elif not tripped and self.max_consecutive_losses > 0 and consec >= self.max_consecutive_losses:
            tripped = True
            reason = f"Max consecutive losses hit ({consec} >= {self.max_consecutive_losses})."
            tripped_at = dt.isoformat()

        self._state = self._state.model_copy(
            update={
                "realized_pnl_usd": new_pnl,
                "daily_loss_pct": loss_pct,
                "consecutive_losses": consec,
                "trades_recorded": self._state.trades_recorded + 1,
                "tripped": tripped,
                "reason": reason,
                "tripped_at_utc": tripped_at,
            }
        )
        return self._state

    def check_allowed(
        self,
        *,
        daily_drawdown_pct: float = 0.0,
        now_utc: str | None = None,
    ) -> tuple[bool, str | None]:
        """Return (allowed, block_reason), automatically clearing at 00:00 UTC."""
        self.reset_if_new_utc_day(now_utc)
        if daily_drawdown_pct >= self.max_daily_loss_pct:
            self.trip(
                f"Daily drawdown limit hit ({daily_drawdown_pct:.2f}% >= {self.max_daily_loss_pct:.2f}%).",
                now_utc=now_utc,
            )
        if self._state.tripped:
            return False, self._state.reason or "Daily circuit breaker active."
        return True, None

    def status(self, now_utc: str | None = None) -> dict[str, Any]:
        """Return JSON-serializable circuit-breaker status dictionary."""
        self.reset_if_new_utc_day(now_utc)
        return self._state.model_dump(mode="json")
