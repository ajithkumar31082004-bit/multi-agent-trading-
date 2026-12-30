"""Causal bar-by-bar multi-strategy backtester, pass/fail gate, and auto-selector."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from xauusd_trading.schemas import TradeAction
from xauusd_trading.strategies.detectors import ALL_STRATEGIES, StrategyFn
from xauusd_trading.strategies.indicators import atr_series
from xauusd_trading.strategies.models import (
    BacktestGateConfig,
    BacktestTrade,
    MultiStrategySelection,
    OHLCVBar,
    StrategyBacktestResult,
    StrategyRegistry,
    StrategySignal,
)


def _compute_metrics(trades: list[BacktestTrade]) -> dict[str, Any]:
    if not trades:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "timeouts": 0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "total_return_r": 0.0,
            "max_drawdown_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
        }

    wins = [t for t in trades if t.r_multiple > 0]
    losses = [t for t in trades if t.r_multiple < 0]
    timeouts = [t for t in trades if t.outcome == "TIMEOUT"]

    gross_win = sum(t.r_multiple for t in wins)
    gross_loss = abs(sum(t.r_multiple for t in losses))
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (9.99 if gross_win > 0 else 0.0)
    total_r = sum(t.r_multiple for t in trades)

    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for t in trades:
        equity += t.r_multiple
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd:
            max_dd = dd

    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "timeouts": len(timeouts),
        "win_rate": round(len(wins) / len(trades), 4),
        "profit_factor": round(min(pf, 9.99), 3),
        "expectancy_r": round(total_r / len(trades), 3),
        "total_return_r": round(total_r, 2),
        "max_drawdown_r": round(max_dd, 2),
        "avg_win_r": round(gross_win / len(wins), 3) if wins else 0.0,
        "avg_loss_r": round(-gross_loss / len(losses), 3) if losses else 0.0,
    }


def backtest_strategy(
    strategy_id: str,
    bars: Sequence[OHLCVBar],
    *,
    dataset: str = "custom",
    strategy_fn: StrategyFn | None = None,
    gate: BacktestGateConfig | None = None,
    min_rr: float = 2.0,
    spread_pips: float = 2.0,
    slippage_pips: float = 0.5,
    max_holding_bars: int = 40,
    cooldown_bars: int = 3,
    oos_fraction: float = 0.30,
) -> tuple[StrategyBacktestResult, list[BacktestTrade]]:
    """Run causal walk-forward simulation for a single strategy on historical OHLCV bars."""
    fn = strategy_fn or ALL_STRATEGIES[strategy_id]
    cfg = gate or BacktestGateConfig()
    # XAU/USD pip convention: 1 pip = $0.10
    cost_usd = (spread_pips + slippage_pips) * 0.10
    n = len(bars)
    if n < 40:
        empty = StrategyBacktestResult(
            strategy_id=strategy_id,
            strategy_name=strategy_id,
            dataset=dataset,
            bars_evaluated=n,
            trades=0,
            wins=0,
            losses=0,
            passed=False,
            fail_reasons=[f"Insufficient bars ({n} < 40)"],
        )
        return empty, []

    all_atrs = atr_series(bars, 14)
    trades: list[BacktestTrade] = []
    strategy_name = strategy_id
    i = 30

    while i < n - 1:
        sig = fn(bars[: i + 1], atr_values=all_atrs[: i + 1], min_rr=min_rr)
        strategy_name = sig.strategy_name
        if sig.action not in (TradeAction.BUY, TradeAction.SELL):
            i += 1
            continue
        if sig.stop_loss is None or sig.take_profit is None:
            i += 1
            continue

        entry_idx = i + 1
        next_bar = bars[entry_idx]
        if sig.action == TradeAction.BUY:
            entry = next_bar.open + cost_usd
            sl = sig.stop_loss
            tp = sig.take_profit
            risk = entry - sl
            if risk <= 0:
                i += 1
                continue
        else:
            entry = next_bar.open - cost_usd
            sl = sig.stop_loss
            tp = sig.take_profit
            risk = sl - entry
            if risk <= 0:
                i += 1
                continue

        # Simulate exit conservatively (SL wins ties inside the same bar)
        exit_idx = min(n - 1, entry_idx + max_holding_bars)
        exit_price = bars[exit_idx].close
        outcome = "TIMEOUT"
        for j in range(entry_idx, min(n, entry_idx + max_holding_bars + 1)):
            b = bars[j]
            if sig.action == TradeAction.BUY:
                if b.low <= sl:
                    exit_idx, exit_price, outcome = j, sl - (slippage_pips * 0.10), "LOSS"
                    break
                if b.high >= tp:
                    exit_idx, exit_price, outcome = j, tp, "WIN"
                    break
            else:
                if b.high >= sl:
                    exit_idx, exit_price, outcome = j, sl + (slippage_pips * 0.10), "LOSS"
                    break
                if b.low <= tp:
                    exit_idx, exit_price, outcome = j, tp, "WIN"
                    break

        r_mult = ((exit_price - entry) / risk) if sig.action == TradeAction.BUY else ((entry - exit_price) / risk)
        trades.append(
            BacktestTrade(
                strategy_id=strategy_id,
                direction="BUY" if sig.action == TradeAction.BUY else "SELL",
                entry_idx=entry_idx,
                exit_idx=exit_idx,
                entry_time=bars[entry_idx].timestamp,
                exit_time=bars[exit_idx].timestamp,
                entry_price=round(entry, 2),
                stop_loss=round(sl, 2),
                take_profit=round(tp, 2),
                exit_price=round(exit_price, 2),
                outcome=outcome,  # type: ignore[arg-type]
                r_multiple=round(r_mult, 3),
            )
        )
        i = exit_idx + max(1, cooldown_bars)

    metrics = _compute_metrics(trades)
    split_idx = int(n * (1.0 - max(0.0, min(0.5, oos_fraction))))
    oos_trades = [t for t in trades if t.entry_idx >= split_idx]
    oos_metrics = _compute_metrics(oos_trades)

    fail_reasons: list[str] = []
    if metrics["trades"] < cfg.min_trades:
        fail_reasons.append(f"trades={metrics['trades']} < min={cfg.min_trades}")
    if metrics["win_rate"] < cfg.min_win_rate:
        fail_reasons.append(f"win_rate={metrics['win_rate']:.1%} < min={cfg.min_win_rate:.1%}")
    if metrics["profit_factor"] < cfg.min_profit_factor:
        fail_reasons.append(f"profit_factor={metrics['profit_factor']:.2f} < min={cfg.min_profit_factor:.2f}")
    if metrics["expectancy_r"] < cfg.min_expectancy_r:
        fail_reasons.append(f"expectancy_r={metrics['expectancy_r']:.3f} < min={cfg.min_expectancy_r:.3f}")
    if metrics["max_drawdown_r"] > cfg.max_drawdown_r:
        fail_reasons.append(f"max_dd_r={metrics['max_drawdown_r']:.2f} > max={cfg.max_drawdown_r:.2f}")
    if cfg.require_oos_positive and (
        oos_metrics["trades"] == 0 or oos_metrics["expectancy_r"] <= 0.0
    ):
        fail_reasons.append(
            f"OOS not positive (trades={oos_metrics['trades']}, exp={oos_metrics['expectancy_r']:.3f}R)"
        )

    result = StrategyBacktestResult(
        strategy_id=strategy_id,
        strategy_name=strategy_name,
        dataset=dataset,
        bars_evaluated=n,
        oos_trades=oos_metrics["trades"],
        oos_expectancy_r=oos_metrics["expectancy_r"] if oos_metrics["trades"] else None,
        oos_profit_factor=oos_metrics["profit_factor"] if oos_metrics["trades"] else None,
        passed=(len(fail_reasons) == 0),
        fail_reasons=fail_reasons,
        **metrics,
    )
    return result, trades


def run_backtest_suite(
    bars: Sequence[OHLCVBar],
    *,
    dataset: str = "custom",
    symbol: str = "GC=F/XAU-USD",
    gate: BacktestGateConfig | None = None,
    min_rr: float = 2.0,
    spread_pips: float = 2.0,
    slippage_pips: float = 0.5,
    max_holding_bars: int = 40,
    cooldown_bars: int = 3,
    oos_fraction: float = 0.30,
) -> StrategyRegistry:
    """Backtest all 7 registered strategies and return a StrategyRegistry scorecard."""
    cfg = gate or BacktestGateConfig()
    results: list[StrategyBacktestResult] = []
    for sid in ALL_STRATEGIES:
        res, _ = backtest_strategy(
            sid,
            bars,
            dataset=dataset,
            gate=cfg,
            min_rr=min_rr,
            spread_pips=spread_pips,
            slippage_pips=slippage_pips,
            max_holding_bars=max_holding_bars,
            cooldown_bars=cooldown_bars,
            oos_fraction=oos_fraction,
        )
        results.append(res)

    results.sort(key=lambda r: (r.passed, r.expectancy_r, r.profit_factor), reverse=True)
    return StrategyRegistry(
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        dataset=dataset,
        symbol=symbol,
        gate=cfg,
        results=results,
        passed_strategy_ids=[r.strategy_id for r in results if r.passed],
    )


def save_registry(registry: StrategyRegistry, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(registry.model_dump_json(indent=2), encoding="utf-8")


def load_registry(path: Path | None) -> StrategyRegistry | None:
    if path is None or not path.is_file():
        return None
    try:
        return StrategyRegistry.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return None


def _normalized_bt_score(bt: StrategyBacktestResult | None) -> float:
    if bt is None:
        return 0.5
    pf_norm = min(max(bt.profit_factor - 1.0, 0.0) / 1.5, 1.0)
    exp_norm = min(max(bt.expectancy_r, 0.0) / 0.8, 1.0)
    return 0.55 * pf_norm + 0.45 * exp_norm


def evaluate_multi_strategy(
    bars: Sequence[OHLCVBar],
    *,
    registry: StrategyRegistry | None = None,
    min_rr: float = 2.0,
    allow_unpassed: bool = False,
) -> MultiStrategySelection:
    """Evaluate all 7 strategies on latest bars and auto-select the best PASSED signal.

    Safety rules:
    - Strategies that failed (or lack) a passing backtest entry in `registry` cannot
      auto-execute unless `allow_unpassed=True` is explicitly set.
    - Conflicting strong opposite signals (BUY vs SELL within 0.15 score) yield HOLD.
    """
    all_atrs = atr_series(bars, 14) if bars else []
    all_signals: list[StrategySignal] = [
        fn(bars, atr_values=all_atrs, min_rr=min_rr) for fn in ALL_STRATEGIES.values()
    ]

    passed_map = registry.passed_map() if registry is not None else {}
    eligible_ids = list(ALL_STRATEGIES.keys()) if allow_unpassed else list(passed_map.keys())

    candidates: list[tuple[float, StrategySignal]] = []
    rejected_unpassed: list[str] = []
    for sig in all_signals:
        if sig.action not in (TradeAction.BUY, TradeAction.SELL):
            continue
        if not allow_unpassed and sig.strategy_id not in passed_map:
            rejected_unpassed.append(sig.strategy_id)
            continue
        bt_score = _normalized_bt_score(passed_map.get(sig.strategy_id))
        score = round(0.45 * sig.confidence + 0.55 * bt_score, 4)
        candidates.append((score, sig))

    if not candidates:
        if rejected_unpassed:
            summary = (
                f"Detected {len(rejected_unpassed)} signal(s) from unpassed strategies "
                f"({', '.join(rejected_unpassed)}); blocked auto-entry."
            )
        else:
            summary = "No backtest-passed strategy triggered on current bar."
        return MultiStrategySelection(
            selected_signal=None,
            selected_score=0.0,
            all_signals=all_signals,
            eligible_strategy_ids=eligible_ids,
            rejected_unpassed_ids=rejected_unpassed,
            summary=summary,
        )

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best_sig = candidates[0]

    # Guard against conflicting high-score opposite setups among passed strategies
    for score, sig in candidates[1:]:
        if sig.action != best_sig.action and (best_score - score) < 0.15:
            return MultiStrategySelection(
                selected_signal=None,
                selected_score=0.0,
                all_signals=all_signals,
                eligible_strategy_ids=eligible_ids,
                rejected_unpassed_ids=rejected_unpassed,
                conflict_detected=True,
                summary=(
                    f"Conflicting passed signals: {best_sig.strategy_id} ({best_sig.action.value}) "
                    f"vs {sig.strategy_id} ({sig.action.value}); holding."
                ),
            )

    return MultiStrategySelection(
        selected_signal=best_sig,
        selected_score=best_score,
        all_signals=all_signals,
        eligible_strategy_ids=eligible_ids,
        rejected_unpassed_ids=rejected_unpassed,
        summary=(
            f"Auto-selected PASSED strategy '{best_sig.strategy_name}' "
            f"({best_sig.action.value} @ {best_sig.entry_price}, SL={best_sig.stop_loss}, "
            f"TP={best_sig.take_profit}, R:R=1:{best_sig.rr_ratio:.2f}, score={best_score:.2f})."
        ),
    )
