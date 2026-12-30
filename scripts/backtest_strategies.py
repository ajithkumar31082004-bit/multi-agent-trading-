#!/usr/bin/env python3
"""Backtest all 7 chart-derived XAU/USD strategies and save passed-strategy registry.

Supports:
- Real public Gold futures historical OHLCV via Yahoo Finance (`--symbol GC=F`)
- Local CSV OHLCV exports from MT5 / OANDA / TradingView (`--csv path/to/file.csv`)

Example:
  python3 scripts/backtest_strategies.py --symbol GC=F --range 5y --interval 1d \
      --save-registry data/strategy_registry.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from xauusd_trading.strategies import (  # noqa: E402
    BacktestGateConfig,
    OHLCVBar,
    run_backtest_suite,
    save_registry,
)


def fetch_yahoo_ohlcv(symbol: str, *, range_str: str, interval: str) -> list[OHLCVBar]:
    """Fetch public historical OHLCV bars from Yahoo Finance chart API."""
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        f"?range={range_str}&interval={interval}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    result = (payload.get("chart") or {}).get("result")
    if not result:
        raise ValueError(f"Yahoo Finance returned no data for {symbol}")
    item = result[0]
    timestamps = item.get("timestamp") or []
    quote = ((item.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    bars: list[OHLCVBar] = []
    for idx, ts in enumerate(timestamps):
        o = opens[idx] if idx < len(opens) else None
        h = highs[idx] if idx < len(highs) else None
        l = lows[idx] if idx < len(lows) else None
        c = closes[idx] if idx < len(closes) else None
        v = volumes[idx] if idx < len(volumes) else 0
        if None in (o, h, l, c) or min(o, h, l, c) <= 0:
            continue
        dt_iso = datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
        bars.append(
            OHLCVBar(
                timestamp=dt_iso,
                open=float(o),
                high=float(h),
                low=float(l),
                close=float(c),
                volume=float(v or 0.0),
            )
        )
    return bars


def load_csv_ohlcv(path: Path) -> list[OHLCVBar]:
    """Load OHLCV bars from a CSV file (columns: timestamp/date/time, open, high, low, close, volume)."""
    bars: list[OHLCVBar] = []
    with path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            lower = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            ts = lower.get("timestamp") or lower.get("date") or lower.get("time") or ""
            try:
                o = float(lower["open"])
                h = float(lower["high"])
                l = float(lower["low"])
                c = float(lower["close"])
                v = float(lower.get("volume") or 0.0)
            except (KeyError, ValueError):
                continue
            if min(o, h, l, c) <= 0:
                continue
            bars.append(OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c, volume=max(0.0, v)))
    return bars


def print_scorecard(registry) -> None:
    print(
        f"\nMulti-Strategy Backtest Scorecard | dataset={registry.dataset} | "
        f"bars={registry.results[0].bars_evaluated if registry.results else 0}"
    )
    print(
        f"Gate: trades>={registry.gate.min_trades}, win>={registry.gate.min_win_rate:.0%}, "
        f"PF>={registry.gate.min_profit_factor:.2f}, exp>={registry.gate.min_expectancy_r:.2f}R, "
        f"maxDD<={registry.gate.max_drawdown_r:.1f}R, oos_positive={registry.gate.require_oos_positive}"
    )
    print("-" * 116)
    print(
        f"{'STRATEGY':<28} {'STATUS':<7} {'TRADES':>6} {'WIN%':>7} {'PF':>6} "
        f"{'EXP(R)':>8} {'RET(R)':>8} {'MAXDD':>7} {'OOS(n/E)':>12}  NOTES"
    )
    print("-" * 116)
    for r in registry.results:
        status = "PASS" if r.passed else "FAIL"
        oos_str = f"{r.oos_trades}/{r.oos_expectancy_r:+.2f}" if r.oos_expectancy_r is not None else f"{r.oos_trades}/n/a"
        note = "eligible for auto-trade" if r.passed else "; ".join(r.fail_reasons[:2])
        print(
            f"{r.strategy_id:<28} {status:<7} {r.trades:>6} {r.win_rate * 100:>6.1f}% "
            f"{r.profit_factor:>6.2f} {r.expectancy_r:>+8.3f} {r.total_return_r:>+8.2f} "
            f"{r.max_drawdown_r:>7.2f} {oos_str:>12}  {note}"
        )
    print("-" * 116)
    print(f"Passed strategies ({len(registry.passed_strategy_ids)}): {registry.passed_strategy_ids}")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Backtest all 7 XAU/USD chart-pattern & SMC strategies.")
    p.add_argument("--symbol", default="GC=F", help="Yahoo Finance symbol (default: GC=F Gold Futures)")
    p.add_argument("--range", dest="range_str", default="5y", help="Yahoo range (e.g., 5y, 730d, 60d)")
    p.add_argument("--interval", default="1d", help="Yahoo interval (e.g., 1d, 1h, 15m)")
    p.add_argument("--csv", type=Path, default=None, help="Load OHLCV from local CSV instead of Yahoo")
    p.add_argument("--spread-pips", type=float, default=2.0)
    p.add_argument("--slippage-pips", type=float, default=0.5)
    p.add_argument("--min-rr", type=float, default=2.0)
    p.add_argument("--min-trades", type=int, default=8)
    p.add_argument("--min-win-rate", type=float, default=0.34)
    p.add_argument("--min-pf", type=float, default=1.15)
    p.add_argument("--min-exp-r", type=float, default=0.05)
    p.add_argument("--max-dd-r", type=float, default=12.0)
    p.add_argument("--require-oos-positive", action="store_true")
    p.add_argument("--max-holding-bars", type=int, default=40)
    p.add_argument("--save-registry", type=Path, default=None, help="Save StrategyRegistry JSON path")
    p.add_argument("--json", action="store_true", help="Print full JSON scorecard")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.csv is not None:
        bars = load_csv_ohlcv(args.csv)
        dataset = str(args.csv)
    else:
        bars = fetch_yahoo_ohlcv(args.symbol, range_str=args.range_str, interval=args.interval)
        dataset = f"yahoo:{args.symbol}:{args.range_str}:{args.interval}"

    gate = BacktestGateConfig(
        min_trades=args.min_trades,
        min_win_rate=args.min_win_rate,
        min_profit_factor=args.min_pf,
        min_expectancy_r=args.min_exp_r,
        max_drawdown_r=args.max_dd_r,
        require_oos_positive=args.require_oos_positive,
    )
    registry = run_backtest_suite(
        bars,
        dataset=dataset,
        symbol=args.symbol,
        gate=gate,
        min_rr=args.min_rr,
        spread_pips=args.spread_pips,
        slippage_pips=args.slippage_pips,
        max_holding_bars=args.max_holding_bars,
    )

    if args.save_registry is not None:
        save_registry(registry, args.save_registry)

    if args.json:
        print(registry.model_dump_json(indent=2))
    else:
        print_scorecard(registry)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
