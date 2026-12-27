# 6-Agent XAU/USD LangGraph Trading System

Production-grade, modular multi-agent AI trading system for **XAU/USD (Spot Gold)** built with **LangGraph (`StateGraph`)**, **Pydantic v2**, deterministic **two-stage Veto Gate risk controls**, **MemorySaver / SqliteSaver checkpointing**, per-node **timeout/retry resilience**, and **real-time WebSocket JSON state streaming** (`astream_events`).

## Graph Topology

```mermaid
flowchart TD
    START([START]) --> MS[market_scanner_node]
    MS --> LIQ[liquidity_node]
    MS --> TECH[technical_node]
    MS --> SENT[sentiment_node]
    LIQ --> VG1{veto_gate_node<br/>Pre-Risk Veto}
    TECH --> VG1
    SENT --> VG1
    VG1 -->|passed = False| ABORT[veto_abort_node<br/>NO_TRADE / HOLD]
    VG1 -->|passed = True| RISK[risk_node<br/>ATR SL + Lot Sizing]
    RISK --> VG2{secondary_risk_veto_node<br/>Post-Risk Hard Check}
    VG2 -->|passed = False| ABORT
    VG2 -->|passed = True| EXEC[execution_node<br/>Paper / OANDA / MT5 / IBKR]
    ABORT --> END([END])
    EXEC --> END
```

## Key Features

- **Typed Shared State (`TradingState` + `TradingStateModel`)**: Includes `symbol`, `timestamp_utc`, `timeframe_data` (`M15`, `H1`, `H4`, `D1`), all 6 agent outputs, `veto_gate_result`, and an append-only `audit_log` reducer (`operator.add`) safe for parallel fan-out writes.
- **6 Specialized Agents** (`with_structured_output` + production system prompts in [prompts.py](src/xauusd_trading/prompts.py)):
  1. `market_scanner_node` — Session (`Asian`/`London`/`Overlap`/`NY`/`Rollover`), spread anomaly, ATR regime, `+/-30m` macro blackout window, freshness check.
  2. `liquidity_node` — BSL/SSL pools, equal highs/lows, Order Blocks, FVGs, session sweeps, stop-hunt probability.
  3. `technical_node` — Top-down D1/H4/H1/M15 confluence, BOS/CHoCH, EMA 20/50/200, RSI-14, MACD, Entry/SL/TP proposal.
  4. `sentiment_node` — DXY inverse correlation, US10Y real yield trend, Fed/CPI/NFP news polarity (`-1.0` to `+1.0`), safe-haven flag.
  5. `risk_node` — Hard capital preservation: max `1%` risk/trade, min `1:2` R:R, max `3%` daily drawdown, max `2` concurrent XAU/USD positions, ATR-adjusted SL buffer, floor-rounded lot sizing.
  6. `execution_node` — Idempotent broker routing (`PAPER_TRADING=true` default) with slippage bounds and adapters for Paper, OANDA v20, MetaTrader 5 bridge, and Interactive Brokers.
- **Deterministic Veto Gates** ([veto_gate.py](src/xauusd_trading/nodes/veto_gate.py)):
  - News Blackout Veto (`+/-30 min` high-impact USD/XAU events)
  - Spread / Liquidity Veto (`spread > max_spread_pips`, abnormal slippage, thin Asian liquidity)
  - Confluence Conflict Veto (Tech vs Sentiment opposing with `confidence > 0.65` each, or active unconfirmed stop-hunt against trade direction)
  - Risk Limit Veto (daily drawdown `>= 3%`, R:R `< 2.0`, invalid/missing SL/TP, lot size `<= 0`, max exposure breached)
  - Stale Data Veto (snapshot age `> 60s`)
- **Live Dashboard Streaming**: [streaming.py](src/xauusd_trading/streaming.py) maps LangGraph `astream_events(version="v2")` into canonical `DashboardStreamEvent` JSON frames over FastAPI WebSocket (`/ws/trading`).

## Quick Start

```bash
cp .env.example .env
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt

# Run the end-to-end 8-scenario paper-trading harness (zero API keys required)
.venv/bin/python run_harness.py

# Run the full test suite
.venv/bin/pytest -v

# Start the live WebSocket dashboard streaming server
.venv/bin/uvicorn xauusd_trading.streaming:create_streaming_app --factory --host 127.0.0.1 --port 8000
```

## Enabling Live LLM or Broker Providers

Set `LLM_PROVIDER` (`openai` | `anthropic` | `google`) with the matching API key and install the optional extra (`pip install -e ".[openai]"`). Keep `PAPER_TRADING=true` until broker credentials and risk limits are verified in practice mode.
