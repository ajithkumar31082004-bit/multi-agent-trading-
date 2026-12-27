"""Deterministic Veto Gate (pre-risk & post-risk) and conditional routing edges."""

from __future__ import annotations

from typing import Any, Literal

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.resilience import make_audit_entry
from xauusd_trading.risk_math import (
    compute_data_age_seconds,
    evaluate_news_blackout,
    validate_sl_tp_geometry,
)
from xauusd_trading.schemas import (
    AccountState,
    BiasDirection,
    ExecutionOrder,
    LiquidityReport,
    MacroEvent,
    MarketContext,
    NodeStatus,
    OrderType,
    RiskPlan,
    RunStatus,
    SentimentReport,
    TechnicalReport,
    TradeAction,
    TradingState,
    VetoGateResult,
    utc_now_iso,
)


def _clamp_score(score: float) -> float:
    return round(max(0.0, min(1.0, score)), 3)


def evaluate_pre_risk_veto(state: TradingState, settings: Settings) -> VetoGateResult:
    """Pure deterministic pre-risk Veto Gate evaluating all non-negotiable abort rules."""
    triggered_by: list[str] = []
    reasons: list[str] = []
    risk_score = 0.05

    ref_now = state.get("reference_now_utc") or utc_now_iso()
    ts = state.get("timestamp_utc")

    # 1. Stale Data Veto (> 60s default)
    if not ts:
        triggered_by.append("STALE_DATA_VETO")
        reasons.append("Missing market snapshot timestamp_utc.")
        risk_score += 0.90
    else:
        age_seconds = compute_data_age_seconds(ts, ref_now)
        if age_seconds > settings.stale_data_seconds:
            triggered_by.append("STALE_DATA_VETO")
            reasons.append(
                f"Market snapshot is stale ({age_seconds:.1f}s > {settings.stale_data_seconds}s threshold)."
            )
            risk_score += 0.55

    # Validate required upstream outputs exist
    market_raw = state.get("market_context")
    liq_raw = state.get("liquidity_report")
    tech_raw = state.get("technical_report")
    sent_raw = state.get("sentiment_report")
    acct_raw = state.get("account_state")

    if not all([market_raw, liq_raw, tech_raw, sent_raw]):
        missing = [
            name
            for name, val in (
                ("market_context", market_raw),
                ("liquidity_report", liq_raw),
                ("technical_report", tech_raw),
                ("sentiment_report", sent_raw),
            )
            if not val
        ]
        triggered_by.append("MISSING_ANALYSIS_VETO")
        reasons.append(f"Missing required upstream reports: {', '.join(missing)}.")
        return VetoGateResult(
            passed=False,
            stage="pre_risk",
            triggered_by=triggered_by,
            reasons=reasons,
            risk_score=1.0,
        )

    market = MarketContext.model_validate(market_raw)
    liquidity = LiquidityReport.model_validate(liq_raw)
    technical = TechnicalReport.model_validate(tech_raw)
    sentiment = SentimentReport.model_validate(sent_raw)
    account = (
        AccountState.model_validate(acct_raw)
        if acct_raw
        else AccountState(equity_usd=settings.account_equity_usd, balance_usd=settings.account_equity_usd)
    )

    # 2. News Blackout Veto (+/- 30 min around high-impact USD/XAU events)
    events = [MacroEvent.model_validate(e) for e in state.get("macro_events", [])]
    blackout_det, catalysts_det, _ = evaluate_news_blackout(
        ref_now, events, settings.news_blackout_minutes
    )
    if market.news_blackout_active or blackout_det:
        catalysts = list(dict.fromkeys(market.active_macro_catalysts + catalysts_det))
        label = ", ".join(catalysts) if catalysts else "high-impact USD/XAU event"
        triggered_by.append("NEWS_BLACKOUT_VETO")
        reasons.append(
            f"High-impact macro event within +/-{settings.news_blackout_minutes} min blackout window: {label}."
        )
        risk_score += 0.65

    # 3. Spread / Liquidity Veto
    m15_spread = float(state.get("timeframe_data", {}).get("M15", {}).get("spread", market.spread_pips))
    spread = max(market.spread_pips, m15_spread)
    if spread > settings.max_spread_pips:
        triggered_by.append("SPREAD_LIQUIDITY_VETO")
        reasons.append(
            f"XAU/USD spread spike ({spread:.2f} pips > max {settings.max_spread_pips:.2f} pips)."
        )
        risk_score += 0.50
    elif market.abnormal_slippage_risk or account.estimated_slippage_pips > settings.max_slippage_pips:
        triggered_by.append("SPREAD_LIQUIDITY_VETO")
        reasons.append(
            f"Abnormal slippage risk ({account.estimated_slippage_pips:.2f} pips > max {settings.max_slippage_pips:.2f} pips)."
        )
        risk_score += 0.45
    elif settings.block_thin_asian_liquidity and market.thin_liquidity:
        triggered_by.append("SPREAD_LIQUIDITY_VETO")
        reasons.append(
            f"Thin {market.session.value} session liquidity with elevated spread ({spread:.2f} pips)."
        )
        risk_score += 0.40

    # 4. Confluence Conflict Veto
    # 4a: Technical vs Sentiment strongly opposing (> 0.65 confidence each)
    opposing_biases = (
        (technical.overall_bias == BiasDirection.BULLISH and sentiment.directional_bias == BiasDirection.BEARISH)
        or (technical.overall_bias == BiasDirection.BEARISH and sentiment.directional_bias == BiasDirection.BULLISH)
    )
    if (
        opposing_biases
        and technical.confidence > settings.confluence_conflict_confidence
        and sentiment.confidence > settings.confluence_conflict_confidence
    ):
        triggered_by.append("CONFLUENCE_CONFLICT_VETO")
        reasons.append(
            f"Technical ({technical.overall_bias.value}, conf={technical.confidence:.2f}) directly opposes "
            f"Sentiment ({sentiment.directional_bias.value}, conf={sentiment.confidence:.2f}) above "
            f"{settings.confluence_conflict_confidence:.2f} threshold."
        )
        risk_score += 0.55

    # 4b: Active unconfirmed stop-hunt against trade direction
    proposed_action = technical.proposed_setup.action
    trade_dir = (
        BiasDirection.BULLISH
        if proposed_action == TradeAction.BUY
        else (BiasDirection.BEARISH if proposed_action == TradeAction.SELL else technical.overall_bias)
    )
    stop_hunt_conflict = liquidity.active_unconfirmed_stop_hunt and (
        liquidity.stop_hunt_against_direction == trade_dir
        or liquidity.stop_hunt_against_direction == BiasDirection.NEUTRAL
    )
    if stop_hunt_conflict:
        triggered_by.append("CONFLUENCE_CONFLICT_VETO")
        reasons.append(
            f"Liquidity Agent flagged active unconfirmed stop-hunt against {trade_dir.value} direction "
            f"(stop_hunt_probability={liquidity.stop_hunt_probability:.2f})."
        )
        risk_score += 0.50

    # 5. Early Risk Limit Veto (fail fast before Risk Node if daily drawdown already breached)
    if account.daily_drawdown_pct >= settings.max_daily_drawdown_pct:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append(
            f"Daily drawdown limit breached ({account.daily_drawdown_pct:.2f}% >= {settings.max_daily_drawdown_pct:.2f}%)."
        )
        risk_score += 0.80

    if account.open_xauusd_positions >= settings.max_concurrent_positions:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append(
            f"Max concurrent XAU/USD positions reached ({account.open_xauusd_positions} >= {settings.max_concurrent_positions})."
        )
        risk_score += 0.60

    # 6. No actionable directional setup
    if proposed_action == TradeAction.HOLD:
        triggered_by.append("NO_SETUP_HOLD")
        reasons.append("Technical Agent proposed HOLD; no actionable trade setup.")
        risk_score = max(risk_score, 0.15)

    # Deduplicate triggered_by while preserving order
    unique_triggers = list(dict.fromkeys(triggered_by))
    passed = len(unique_triggers) == 0

    if passed:
        # Calibrate informational risk score based on volatility & stop-hunt probability
        vol_bonus = {"low": 0.0, "normal": 0.10, "extreme": 0.25}[market.volatility_regime.value]
        risk_score = _clamp_score(0.05 + vol_bonus + liquidity.stop_hunt_probability * 0.25)
    else:
        risk_score = _clamp_score(max(risk_score, 0.70 if "NO_SETUP_HOLD" not in unique_triggers else 0.15))

    return VetoGateResult(
        passed=passed,
        stage="pre_risk",
        triggered_by=unique_triggers,
        reasons=reasons,
        risk_score=risk_score,
    )


def evaluate_post_risk_veto(state: TradingState, settings: Settings) -> VetoGateResult:
    """Secondary deterministic hard-risk check immediately after Risk Management."""
    triggered_by: list[str] = []
    reasons: list[str] = []
    risk_score = 0.05

    risk_raw = state.get("risk_plan")
    if not risk_raw:
        return VetoGateResult(
            passed=False,
            stage="post_risk",
            triggered_by=["RISK_LIMIT_VETO"],
            reasons=["Missing RiskPlan after risk_node."],
            risk_score=1.0,
        )

    plan = RiskPlan.model_validate(risk_raw)
    acct_raw = state.get("account_state")
    account = (
        AccountState.model_validate(acct_raw)
        if acct_raw
        else AccountState(equity_usd=settings.account_equity_usd, balance_usd=settings.account_equity_usd)
    )

    # Re-verify snapshot freshness before sending any order
    ref_now = state.get("reference_now_utc") or utc_now_iso()
    if state.get("timestamp_utc"):
        age_seconds = compute_data_age_seconds(state["timestamp_utc"], ref_now)
        if age_seconds > settings.stale_data_seconds:
            triggered_by.append("STALE_DATA_VETO")
            reasons.append(f"Snapshot went stale before execution ({age_seconds:.1f}s > {settings.stale_data_seconds}s).")
            risk_score += 0.65

    if not plan.approved:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.extend(plan.rejection_reasons or ["Risk Management rejected the trade plan."])
        risk_score += 0.75

    if account.daily_drawdown_pct >= settings.max_daily_drawdown_pct:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append(
            f"Daily drawdown >= limit ({account.daily_drawdown_pct:.2f}% >= {settings.max_daily_drawdown_pct:.2f}%)."
        )
        risk_score += 0.85

    if plan.rr_ratio < settings.min_risk_reward_ratio:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append(f"R:R ratio ({plan.rr_ratio:.2f}) below minimum ({settings.min_risk_reward_ratio:.2f}).")
        risk_score += 0.60

    geom_ok, geom_reasons = validate_sl_tp_geometry(
        plan.action, plan.entry_price, plan.stop_loss, plan.take_profit
    )
    if not plan.sl_tp_valid or not geom_ok:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.extend(geom_reasons or ["Missing or invalid SL/TP geometry."])
        risk_score += 0.70

    if plan.lot_size <= 0.0:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append(f"Invalid lot size ({plan.lot_size:.2f} <= 0).")
        risk_score += 0.65

    if plan.risk_pct > settings.max_risk_per_trade_pct + 1e-6:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append(
            f"Risk per trade ({plan.risk_pct:.2f}%) exceeds max ({settings.max_risk_per_trade_pct:.2f}%)."
        )
        risk_score += 0.80

    if not plan.max_exposure_check_passed or account.open_xauusd_positions >= settings.max_concurrent_positions:
        triggered_by.append("RISK_LIMIT_VETO")
        reasons.append("Max concurrent XAU/USD exposure check failed.")
        risk_score += 0.60

    unique_triggers = list(dict.fromkeys(triggered_by))
    passed = len(unique_triggers) == 0
    return VetoGateResult(
        passed=passed,
        stage="post_risk",
        triggered_by=unique_triggers,
        reasons=list(dict.fromkeys(reasons)),
        risk_score=_clamp_score(risk_score if not passed else 0.12),
    )


def make_veto_gate_node(settings: Settings | None = None):
    cfg = settings or get_settings()

    async def veto_gate_node(state: TradingState) -> dict[str, Any]:
        result = evaluate_pre_risk_veto(state, cfg)
        status = NodeStatus.OK if result.passed else NodeStatus.VETOED
        summary = (
            f"PRE-RISK VETO PASSED (risk_score={result.risk_score:.2f})"
            if result.passed
            else f"PRE-RISK VETO ABORT [{', '.join(result.triggered_by)}]: {'; '.join(result.reasons)}"
        )
        return {
            "veto_gate_result": result.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="veto_gate_node",
                    status=status,
                    summary=summary,
                    details=result.model_dump(mode="json"),
                )
            ],
        }

    return veto_gate_node


def make_secondary_risk_veto_node(settings: Settings | None = None):
    cfg = settings or get_settings()

    async def secondary_risk_veto_node(state: TradingState) -> dict[str, Any]:
        result = evaluate_post_risk_veto(state, cfg)
        status = NodeStatus.OK if result.passed else NodeStatus.VETOED
        summary = (
            f"POST-RISK HARD CHECK PASSED (risk_score={result.risk_score:.2f})"
            if result.passed
            else f"POST-RISK VETO ABORT [{', '.join(result.triggered_by)}]: {'; '.join(result.reasons)}"
        )
        return {
            "veto_gate_result": result.model_dump(mode="json"),
            "audit_log": [
                make_audit_entry(
                    node="secondary_risk_veto_node",
                    status=status,
                    summary=summary,
                    details=result.model_dump(mode="json"),
                )
            ],
        }

    return secondary_risk_veto_node


async def veto_abort_node(state: TradingState) -> dict[str, Any]:
    """Terminal safe-abort node emitting NO_TRADE ExecutionOrder and logging veto reasons."""
    veto = VetoGateResult.model_validate(state["veto_gate_result"])
    run_id = state.get("run_id", "unknown")
    is_hold_only = veto.triggered_by == ["NO_SETUP_HOLD"]
    final_status = RunStatus.HOLD if is_hold_only else RunStatus.NO_TRADE

    order = ExecutionOrder(
        action=TradeAction.HOLD,
        order_type=OrderType.NONE,
        symbol=state.get("symbol", "XAU/USD"),
        lot_size=0.0,
        idempotency_key=f"abort-{run_id[:16]}",
        mode="dry-run",
        broker_provider="none",
        broker_status="NO_TRADE",
        broker_response={
            "veto_stage": veto.stage,
            "triggered_by": veto.triggered_by,
            "reasons": veto.reasons,
            "risk_score": veto.risk_score,
        },
        summary=f"ABORT -> {final_status.value}: {'; '.join(veto.reasons)}",
    )
    return {
        "execution_order": order.model_dump(mode="json"),
        "final_status": final_status.value,
        "audit_log": [
            make_audit_entry(
                node="veto_abort_node",
                status=NodeStatus.VETOED if not is_hold_only else NodeStatus.SKIPPED,
                summary=order.summary,
                details={"final_status": final_status.value, "triggered_by": veto.triggered_by},
            )
        ],
    }


def route_after_pre_risk_veto(state: TradingState) -> Literal["risk_node", "veto_abort_node"]:
    """Conditional routing edge immediately after pre-risk veto_gate_node."""
    veto = state.get("veto_gate_result", {})
    return "risk_node" if veto.get("passed") is True else "veto_abort_node"


def route_after_post_risk_veto(state: TradingState) -> Literal["execution_node", "veto_abort_node"]:
    """Conditional routing edge immediately after secondary_risk_veto_node."""
    veto = state.get("veto_gate_result", {})
    return "execution_node" if veto.get("passed") is True else "veto_abort_node"
