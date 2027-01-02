"""Isolated 8-Leg Zcash (ZEC) 75x Paper-Trading Pyramid Desk.

Completely isolated from the XAU/USD 6-agent LangGraph desk.
Hard-enforces paper-only execution (`paper_only=True`).

Roster (1 leg each, exact order):
    ["Analyst", "Trader", "Risk", "Broker", "Quant", "Research", "Assistant", "Boss"]
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from xauusd_trading.notifications.telegram_notifier import TelegramNotifier
from xauusd_trading.schemas import parse_iso_utc

ZCASH_ROSTER: tuple[str, ...] = (
    "Analyst",
    "Trader",
    "Risk",
    "Broker",
    "Quant",
    "Research",
    "Assistant",
    "Boss",
)

StaffStatus = Literal["IDLE", "ACTIVE", "FIRED", "DONE FOR DAY"]
Direction = Literal["LONG", "SHORT"]


class ZcashLeg(BaseModel):
    """Single pyramided paper leg owned by one desk staff member."""

    model_config = ConfigDict(extra="forbid")

    leg_index: int
    role: str
    direction: Direction
    trigger_price: float
    entry_fill: float
    margin_usd: float
    notional_usd: float
    qty: float
    entry_fee_usd: float
    entry_slippage_usd: float
    opened_at_utc: str
    exit_price: float | None = None
    exit_fill: float | None = None
    exit_fee_usd: float = 0.0
    exit_slippage_usd: float = 0.0
    realized_pnl_usd: float | None = None
    closed_at_utc: str | None = None


class ZcashTickOutcome(BaseModel):
    """Result returned by processing a single ZEC mark price tick."""

    model_config = ConfigDict(extra="forbid")

    price: float
    timestamp_utc: str
    opened_legs: list[dict[str, Any]] = []
    closed_legs: list[dict[str, Any]] = []
    fired_events: list[dict[str, Any]] = []
    stopped_for_day: bool = False
    status: dict[str, Any]


class ZcashPyramidDesk:
    """Self-contained 8-leg ZEC 75x paper-trading pyramid state machine."""

    def __init__(
        self,
        *,
        paper_only: bool = True,
        start_equity: float = 80.0,
        leverage: int = 75,
        turn_trigger_pct: float = 0.155,
        pyramid_step_pct: float = 0.274,
        single_leg_stop_pct: float = 0.465,
        multi_leg_trail_pct: float = 0.543,
        enable_taker_fee: bool = True,
        taker_fee_pct: float = 0.05,
        enable_slippage: bool = True,
        slippage_pct: float = 0.02,
        now_utc: str | None = None,
    ) -> None:
        if not paper_only:
            raise ValueError("ZcashPyramidDesk is hard-locked to PAPER_ONLY=true mode.")
        self.paper_only = True
        self.start_equity = float(start_equity)
        self.equity = float(start_equity)
        self.leverage = int(leverage)
        self.turn_trigger_pct = float(turn_trigger_pct)
        self.pyramid_step_pct = float(pyramid_step_pct)
        self.single_leg_stop_pct = float(single_leg_stop_pct)
        self.multi_leg_trail_pct = float(multi_leg_trail_pct)
        self.enable_taker_fee = bool(enable_taker_fee)
        self.taker_fee_pct = float(taker_fee_pct)
        self.enable_slippage = bool(enable_slippage)
        self.slippage_pct = float(slippage_pct)

        dt = parse_iso_utc(now_utc) if now_utc else datetime.now(timezone.utc)
        self.utc_day: str = dt.strftime("%Y-%m-%d")
        self.pivot_price: float | None = None
        self.last_price: float | None = None
        self.best_price: float | None = None
        self.direction: Direction | None = None
        self.stopped_for_day: bool = False
        self.open_legs: list[ZcashLeg] = []
        self.closed_history: list[ZcashLeg] = []
        self.fired_events: list[dict[str, Any]] = []
        self.total_fees_usd: float = 0.0
        self.total_slippage_usd: float = 0.0
        self.total_realized_pnl_usd: float = 0.0
        self.staff_status: dict[str, StaffStatus] = {role: "IDLE" for role in ZCASH_ROSTER}
        self.staff_last_pnl: dict[str, float | None] = {role: None for role in ZCASH_ROSTER}

    def _rollover_if_new_day(self, ts: str) -> None:
        day = parse_iso_utc(ts).strftime("%Y-%m-%d")
        if day != self.utc_day:
            self.utc_day = day
            self.stopped_for_day = False
            if not self.open_legs:
                self.staff_status = {role: "IDLE" for role in ZCASH_ROSTER}
                self.pivot_price = None
                self.best_price = None
                self.direction = None

    def _apply_entry_slip(self, price: float, direction: Direction) -> tuple[float, float]:
        if not self.enable_slippage or self.slippage_pct <= 0:
            return price, 0.0
        slip = price * (self.slippage_pct / 100.0)
        fill = price + slip if direction == "LONG" else price - slip
        return fill, slip

    def _apply_exit_slip(self, price: float, direction: Direction) -> tuple[float, float]:
        if not self.enable_slippage or self.slippage_pct <= 0:
            return price, 0.0
        slip = price * (self.slippage_pct / 100.0)
        fill = price - slip if direction == "LONG" else price + slip
        return fill, slip

    def _fee(self, notional: float) -> float:
        if not self.enable_taker_fee or self.taker_fee_pct <= 0:
            return 0.0
        return notional * (self.taker_fee_pct / 100.0)

    def _leg_gross_pnl(self, leg: ZcashLeg, mark_price: float) -> float:
        if leg.direction == "LONG":
            return (mark_price - leg.entry_fill) * leg.qty
        return (leg.entry_fill - mark_price) * leg.qty

    def _total_unrealized_pnl(self, mark_price: float) -> float:
        return sum(self._leg_gross_pnl(leg, mark_price) for leg in self.open_legs)

    def _open_leg(self, *, price: float, direction: Direction, margin_usd: float, ts: str) -> ZcashLeg:
        leg_idx = len(self.open_legs)
        role = ZCASH_ROSTER[leg_idx]
        entry_fill, slip_per_unit = self._apply_entry_slip(price, direction)
        notional = margin_usd * self.leverage
        qty = notional / entry_fill if entry_fill > 0 else 0.0
        entry_fee = self._fee(notional)
        slip_usd = abs(slip_per_unit) * qty

        self.total_fees_usd += entry_fee
        self.total_slippage_usd += slip_usd
        # Reserve entry fee out of running paper equity transparently
        self.equity = max(0.0, self.equity - entry_fee)

        leg = ZcashLeg(
            leg_index=leg_idx,
            role=role,
            direction=direction,
            trigger_price=round(price, 6),
            entry_fill=round(entry_fill, 6),
            margin_usd=round(margin_usd, 4),
            notional_usd=round(notional, 4),
            qty=qty,
            entry_fee_usd=round(entry_fee, 4),
            entry_slippage_usd=round(slip_usd, 4),
            opened_at_utc=ts,
        )
        self.open_legs.append(leg)
        self.staff_status[role] = "ACTIVE"
        return leg

    def _close_all_legs(self, *, exit_price: float, reason: str, ts: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        closed_payloads: list[dict[str, Any]] = []
        fired_payloads: list[dict[str, Any]] = []
        boss_closed = False

        # Compute each leg's realized PnL transparently and update paper equity
        for leg in self.open_legs:
            exit_fill, slip_per_unit = self._apply_exit_slip(exit_price, leg.direction)
            exit_notional = exit_fill * leg.qty
            exit_fee = self._fee(exit_notional)
            slip_usd = abs(slip_per_unit) * leg.qty
            gross_pnl = self._leg_gross_pnl(leg, exit_fill)
            # Entry fee already deducted on open; report full net leg PnL including entry+exit fees
            net_leg_pnl = gross_pnl - leg.entry_fee_usd - exit_fee

            self.total_fees_usd += exit_fee
            self.total_slippage_usd += slip_usd
            self.total_realized_pnl_usd += net_leg_pnl
            # Equity already had entry_fee subtracted, so add gross_pnl - exit_fee
            self.equity = max(0.0, self.equity + gross_pnl - exit_fee)

            closed_leg = leg.model_copy(
                update={
                    "exit_price": round(exit_price, 6),
                    "exit_fill": round(exit_fill, 6),
                    "exit_fee_usd": round(exit_fee, 4),
                    "exit_slippage_usd": round(slip_usd, 4),
                    "realized_pnl_usd": round(net_leg_pnl, 4),
                    "closed_at_utc": ts,
                }
            )
            self.closed_history.append(closed_leg)
            self.staff_last_pnl[leg.role] = round(net_leg_pnl, 4)

            if leg.role == "Boss":
                boss_closed = True

            if net_leg_pnl < 0:
                self.staff_status[leg.role] = "FIRED"
                alert_text = TelegramNotifier.format_fired_message(
                    role=leg.role,
                    direction=leg.direction,
                    entry=leg.entry_fill,
                    exit_price=exit_fill,
                    realized_pnl=net_leg_pnl,
                    paper_equity=self.equity,
                )
                fired_event = {
                    "type": "desk_member_fired",
                    "role": leg.role,
                    "legIndex": leg.leg_index,
                    "direction": leg.direction,
                    "entry": closed_leg.entry_fill,
                    "exit": closed_leg.exit_fill,
                    "realizedPnl": closed_leg.realized_pnl_usd,
                    "paperEquity": round(self.equity, 2),
                    "reason": reason,
                    "message": alert_text,
                    "timestamp": ts,
                }
                self.fired_events.append(fired_event)
                if len(self.fired_events) > 100:
                    self.fired_events = self.fired_events[-100:]
                fired_payloads.append(fired_event)
            else:
                self.staff_status[leg.role] = "DONE FOR DAY"

            closed_payloads.append(closed_leg.model_dump(mode="json"))

        if boss_closed:
            self.stopped_for_day = True
            for role in ZCASH_ROSTER:
                if self.staff_status[role] != "FIRED":
                    self.staff_status[role] = "DONE FOR DAY"

        self.open_legs = []
        self.direction = None
        self.best_price = None
        self.pivot_price = exit_price
        return closed_payloads, fired_payloads

    def process_tick(self, price: float, *, timestamp_utc: str | None = None) -> ZcashTickOutcome:
        """Advance the 8-leg pyramid state machine on a single ZEC/USDT mark price tick."""
        if price <= 0:
            raise ValueError("ZEC tick price must be positive.")
        ts = timestamp_utc or datetime.now(timezone.utc).isoformat()
        self._rollover_if_new_day(ts)
        self.last_price = price

        opened_payloads: list[dict[str, Any]] = []
        closed_payloads: list[dict[str, Any]] = []
        fired_payloads: list[dict[str, Any]] = []

        if self.stopped_for_day:
            return ZcashTickOutcome(
                price=price,
                timestamp_utc=ts,
                stopped_for_day=True,
                status=self.status(),
            )

        # Initialize pivot on first tick
        if self.pivot_price is None:
            self.pivot_price = price
            return ZcashTickOutcome(price=price, timestamp_utc=ts, status=self.status())

        # Case 1: Flat — wait for 0.155% turn from pivot to launch Leg 1 (Analyst)
        if not self.open_legs:
            move_pct = ((price - self.pivot_price) / self.pivot_price) * 100.0
            if self.equity <= 0:
                self.stopped_for_day = True
            elif abs(move_pct) >= self.turn_trigger_pct - 1e-12:
                direction: Direction = "LONG" if move_pct > 0 else "SHORT"
                self.direction = direction
                self.best_price = price
                leg = self._open_leg(
                    price=price,
                    direction=direction,
                    margin_usd=self.equity,
                    ts=ts,
                )
                opened_payloads.append(leg.model_dump(mode="json"))
            return ZcashTickOutcome(
                price=price,
                timestamp_utc=ts,
                opened_legs=opened_payloads,
                closed_legs=closed_payloads,
                fired_events=fired_payloads,
                stopped_for_day=self.stopped_for_day,
                status=self.status(),
            )

        # Case 2: Position open (1..8 legs)
        assert self.direction is not None
        assert self.best_price is not None

        if self.direction == "LONG":
            if price > self.best_price:
                self.best_price = price
            drawdown_from_best_pct = ((self.best_price - price) / self.best_price) * 100.0
        else:
            if price < self.best_price:
                self.best_price = price
            drawdown_from_best_pct = ((price - self.best_price) / self.best_price) * 100.0

        # Check stop/trail FIRST (before adding pyramid legs)
        stop_threshold = (
            self.single_leg_stop_pct if len(self.open_legs) == 1 else self.multi_leg_trail_pct
        )
        if drawdown_from_best_pct >= stop_threshold - 1e-12:
            stop_label = "SINGLE_LEG_STOP" if len(self.open_legs) == 1 else "MULTI_LEG_TRAIL_STOP"
            closed_payloads, fired_payloads = self._close_all_legs(
                exit_price=price, reason=stop_label, ts=ts
            )
            return ZcashTickOutcome(
                price=price,
                timestamp_utc=ts,
                opened_legs=opened_payloads,
                closed_legs=closed_payloads,
                fired_events=fired_payloads,
                stopped_for_day=self.stopped_for_day,
                status=self.status(),
            )

        # Check pyramid expansion (+0.274% from last leg trigger price) using 100% of unrealized profit
        while len(self.open_legs) < len(ZCASH_ROSTER):
            last_entry = self.open_legs[-1].trigger_price
            if self.direction == "LONG":
                favor_pct = ((price - last_entry) / last_entry) * 100.0
            else:
                favor_pct = ((last_entry - price) / last_entry) * 100.0

            if favor_pct < self.pyramid_step_pct - 1e-12:
                break

            unrealized = self._total_unrealized_pnl(price)
            if unrealized <= 0:
                break

            leg = self._open_leg(
                price=price,
                direction=self.direction,
                margin_usd=unrealized,
                ts=ts,
            )
            opened_payloads.append(leg.model_dump(mode="json"))

        return ZcashTickOutcome(
            price=price,
            timestamp_utc=ts,
            opened_legs=opened_payloads,
            closed_legs=closed_payloads,
            fired_events=fired_payloads,
            stopped_for_day=self.stopped_for_day,
            status=self.status(),
        )

    def reset_desk(self, *, now_utc: str | None = None, reset_equity: bool = False) -> dict[str, Any]:
        """Reset daily stop state cleanly (optionally resetting paper equity for test runs)."""
        dt = parse_iso_utc(now_utc) if now_utc else datetime.now(timezone.utc)
        self.utc_day = dt.strftime("%Y-%m-%d")
        self.stopped_for_day = False
        self.open_legs = []
        self.direction = None
        self.best_price = None
        self.pivot_price = None
        self.staff_status = {role: "IDLE" for role in ZCASH_ROSTER}
        if reset_equity:
            self.equity = self.start_equity
            self.total_fees_usd = 0.0
            self.total_slippage_usd = 0.0
            self.total_realized_pnl_usd = 0.0
            self.closed_history = []
            self.fired_events = []
            self.staff_last_pnl = {role: None for role in ZCASH_ROSTER}
        return self.status()

    def status(self) -> dict[str, Any]:
        """Return full JSON-serializable state snapshot for REST and WebSocket views."""
        mark = self.last_price
        unrealized = self._total_unrealized_pnl(mark) if (mark is not None and self.open_legs) else 0.0
        stop_threshold_pct: float | None = None
        stop_price: float | None = None
        trail_dist_pct: float | None = None
        next_pyramid_price: float | None = None

        if self.open_legs and self.best_price is not None and self.direction is not None:
            stop_threshold_pct = (
                self.single_leg_stop_pct if len(self.open_legs) == 1 else self.multi_leg_trail_pct
            )
            if self.direction == "LONG":
                stop_price = round(self.best_price * (1.0 - stop_threshold_pct / 100.0), 4)
                if mark is not None:
                    trail_dist_pct = round(((mark - stop_price) / self.best_price) * 100.0, 3)
                if len(self.open_legs) < len(ZCASH_ROSTER):
                    next_pyramid_price = round(
                        self.open_legs[-1].trigger_price * (1.0 + self.pyramid_step_pct / 100.0), 4
                    )
            else:
                stop_price = round(self.best_price * (1.0 + stop_threshold_pct / 100.0), 4)
                if mark is not None:
                    trail_dist_pct = round(((stop_price - mark) / self.best_price) * 100.0, 3)
                if len(self.open_legs) < len(ZCASH_ROSTER):
                    next_pyramid_price = round(
                        self.open_legs[-1].trigger_price * (1.0 - self.pyramid_step_pct / 100.0), 4
                    )

        staff = [
            {
                "legIndex": idx,
                "role": role,
                "status": self.staff_status[role],
                "lastPnl": self.staff_last_pnl[role],
                "activeLeg": next(
                    (l.model_dump(mode="json") for l in self.open_legs if l.role == role),
                    None,
                ),
            }
            for idx, role in enumerate(ZCASH_ROSTER)
        ]

        return {
            "symbol": "ZEC/USDT",
            "paperOnly": self.paper_only,
            "utcDay": self.utc_day,
            "startEquity": round(self.start_equity, 2),
            "paperEquity": round(self.equity, 2),
            "totalEquityWithUnrealized": round(self.equity + unrealized, 2),
            "unrealizedPnl": round(unrealized, 2),
            "realizedPnl": round(self.total_realized_pnl_usd, 2),
            "totalFeesUsd": round(self.total_fees_usd, 4),
            "totalSlippageUsd": round(self.total_slippage_usd, 4),
            "leverage": self.leverage,
            "pivotPrice": round(self.pivot_price, 4) if self.pivot_price is not None else None,
            "lastPrice": round(self.last_price, 4) if self.last_price is not None else None,
            "bestPrice": round(self.best_price, 4) if self.best_price is not None else None,
            "direction": self.direction,
            "activeLegCount": len(self.open_legs),
            "stopThresholdPct": stop_threshold_pct,
            "stopPrice": stop_price,
            "trailDistancePct": trail_dist_pct,
            "nextPyramidPrice": next_pyramid_price,
            "stoppedForDay": self.stopped_for_day,
            "feesEnabled": self.enable_taker_fee,
            "takerFeePct": self.taker_fee_pct,
            "slippageEnabled": self.enable_slippage,
            "slippagePct": self.slippage_pct,
            "staff": staff,
            "openLegs": [l.model_dump(mode="json") for l in self.open_legs],
            "recentFiredEvents": self.fired_events[-10:],
            "closedTradeCount": len(self.closed_history),
        }
