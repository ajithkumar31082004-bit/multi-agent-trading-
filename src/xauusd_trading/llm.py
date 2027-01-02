"""LLM factory using with_structured_output plus deterministic mock LLM for paper trading tests."""

from __future__ import annotations

import json
from typing import Any, Protocol, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.risk_math import (
    classify_spread_status,
    classify_trading_session,
    classify_volatility_regime,
    compute_data_age_seconds,
    compute_deterministic_risk_plan,
    evaluate_news_blackout,
)
from xauusd_trading.schemas import (
    AccountState,
    BiasDirection,
    LiquidityPool,
    LiquidityReport,
    MacroEvent,
    MacroInputs,
    MarketContext,
    PriceZone,
    ProposedTradeSetup,
    RiskPlan,
    SentimentReport,
    SweepEvent,
    TechnicalReport,
    Timeframe,
    TimeframeSnapshot,
    TimeframeTechnicals,
    TradeAction,
)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class StructuredAgentLLM(Protocol):
    """Minimal contract shared by real LangChain LLMs and deterministic MockStructuredLLM."""

    async def invoke_structured(
        self,
        *,
        node_name: str,
        system_prompt: str,
        payload: dict[str, Any],
        schema: type[SchemaT],
    ) -> SchemaT: ...


class LangChainStructuredLLM:
    """Adapter around LangChain chat models using `.with_structured_output(schema)`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._chat_model = self._build_model(settings)

    @staticmethod
    def _build_model(settings: Settings) -> Any:
        provider = settings.llm_provider
        if provider == "openai":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                timeout=settings.llm_request_timeout_seconds,
                api_key=settings.openai_api_key,
            )
        if provider == "anthropic":
            from langchain_anthropic import ChatAnthropic

            return ChatAnthropic(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                timeout=settings.llm_request_timeout_seconds,
                api_key=settings.anthropic_api_key,
            )
        if provider == "google":
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                timeout=settings.llm_request_timeout_seconds,
                google_api_key=settings.google_api_key,
            )
        raise ValueError(f"Unsupported LLM provider: {provider}")

    async def invoke_structured(
        self,
        *,
        node_name: str,
        system_prompt: str,
        payload: dict[str, Any],
        schema: type[SchemaT],
    ) -> SchemaT:
        runnable = self._chat_model.with_structured_output(schema)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=(
                    f"Analyze this {node_name} snapshot for XAU/USD and return strictly validated "
                    f"{schema.__name__} JSON:\n\n{json.dumps(payload, indent=2)}"
                )
            ),
        ]
        result = await runnable.ainvoke(messages)
        if isinstance(result, schema):
            return result
        return schema.model_validate(result)


class MockStructuredLLM:
    """Deterministic structured LLM that analyzes real payload values without external API calls.

    Honors the exact same Pydantic v2 schema validation contract as live LLM providers,
    allowing realistic end-to-end paper trading and automated CI testing.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def invoke_structured(
        self,
        *,
        node_name: str,
        system_prompt: str,
        payload: dict[str, Any],
        schema: type[SchemaT],
    ) -> SchemaT:
        del system_prompt  # Prompts are still passed for parity with live LLM calls
        handlers = {
            MarketContext: self._market_context,
            LiquidityReport: self._liquidity_report,
            TechnicalReport: self._technical_report,
            SentimentReport: self._sentiment_report,
            RiskPlan: self._risk_plan,
        }
        handler = handlers.get(schema)
        if handler is None:
            raise ValueError(f"MockStructuredLLM has no handler for schema {schema.__name__}")
        return handler(payload)  # type: ignore[return-value]

    def _market_context(self, payload: dict[str, Any]) -> MarketContext:
        ts = payload["timestamp_utc"]
        ref_now = payload["reference_now_utc"]
        tf_data = {k: TimeframeSnapshot.model_validate(v) for k, v in payload["timeframe_data"].items()}
        events = [MacroEvent.model_validate(e) for e in payload.get("macro_events", [])]
        account = AccountState.model_validate(payload["account_state"])

        m15 = tf_data["M15"]
        h1 = tf_data["H1"]
        h4 = tf_data["H4"]

        session = classify_trading_session(ts)
        spread = m15.spread
        spread_status = classify_spread_status(spread, self.settings.max_spread_pips)
        vol_regime = classify_volatility_regime(m15.atr_14, h1.atr_14, h4.atr_14)
        blackout, catalysts, nearest_min = evaluate_news_blackout(
            ref_now, events, self.settings.news_blackout_minutes
        )
        age_s = compute_data_age_seconds(ts, ref_now)
        thin_liq = session.value in {"Asian", "Rollover"} and (
            m15.volume < 800 or spread > self.settings.max_spread_pips * 0.85
        )
        abnormal_slippage = account.estimated_slippage_pips > self.settings.max_slippage_pips

        return MarketContext(
            session=session,
            volatility_regime=vol_regime,
            spread_pips=spread,
            spread_status=spread_status,
            thin_liquidity=thin_liq,
            abnormal_slippage_risk=abnormal_slippage,
            active_macro_catalysts=catalysts,
            news_blackout_active=blackout,
            minutes_to_nearest_high_impact=nearest_min,
            data_freshness_seconds=age_s,
            summary=(
                f"{session.value} session | vol={vol_regime.value} | spread={spread:.1f}p "
                f"({spread_status.value}) | blackout={blackout} | age={age_s:.1f}s"
            ),
        )

    def _liquidity_report(self, payload: dict[str, Any]) -> LiquidityReport:
        tf_data = {k: TimeframeSnapshot.model_validate(v) for k, v in payload["timeframe_data"].items()}
        h1 = tf_data["H1"]
        h4 = tf_data["H4"]
        m15 = tf_data["M15"]
        override = payload.get("liquidity_signals", {})

        bsl_level = round(max(h1.high, h4.high) + 4.5, 2)
        ssl_level = round(min(h1.low, h4.low) - 4.0, 2)
        eq_highs = [round(h1.high, 2), round(h1.high - 0.3, 2)]
        eq_lows = [round(h1.low, 2), round(h1.low + 0.3, 2)]

        bullish_structure = m15.close >= (m15.ema_20 or m15.open)
        bias = (
            BiasDirection(override["liquidity_bias"])
            if "liquidity_bias" in override
            else (BiasDirection.BULLISH if bullish_structure else BiasDirection.BEARISH)
        )

        stop_hunt_prob = float(override.get("stop_hunt_probability", 0.28))
        active_unconfirmed = bool(override.get("active_unconfirmed_stop_hunt", False))
        against_dir = BiasDirection(override.get("stop_hunt_against_direction", BiasDirection.NEUTRAL.value))

        sweeps = [
            SweepEvent(
                session_level="ASIAN_LOW" if bias == BiasDirection.BULLISH else "ASIAN_HIGH",
                price=round(m15.low if bias == BiasDirection.BULLISH else m15.high, 2),
                direction="downside_sweep" if bias == BiasDirection.BULLISH else "upside_sweep",
                confirmed_rejection=not active_unconfirmed,
            )
        ]

        return LiquidityReport(
            bsl_pools=[
                LiquidityPool(
                    level=bsl_level,
                    pool_type="BSL",
                    timeframe=Timeframe.H4,
                    strength="strong",
                    notes="Resting stops above H4 swing high",
                )
            ],
            ssl_pools=[
                LiquidityPool(
                    level=ssl_level,
                    pool_type="SSL",
                    timeframe=Timeframe.H1,
                    strength="moderate",
                    notes="Liquidity resting beneath H1 intraday low",
                )
            ],
            equal_highs=eq_highs,
            equal_lows=eq_lows,
            order_blocks=[
                PriceZone(
                    zone_type="OB_BULLISH" if bias == BiasDirection.BULLISH else "OB_BEARISH",
                    timeframe=Timeframe.H1,
                    low=round(m15.low - 1.5, 2),
                    high=round(m15.low + 1.5, 2),
                    filled=False,
                )
            ],
            fair_value_gaps=[
                PriceZone(
                    zone_type="FVG_BULLISH" if bias == BiasDirection.BULLISH else "FVG_BEARISH",
                    timeframe=Timeframe.M15,
                    low=round(m15.close - 3.2, 2),
                    high=round(m15.close - 0.8, 2),
                    filled=False,
                )
            ],
            sweeps_detected=sweeps,
            stop_hunt_probability=stop_hunt_prob,
            active_unconfirmed_stop_hunt=active_unconfirmed,
            stop_hunt_against_direction=against_dir,
            liquidity_bias=bias,
            summary=(
                f"Liquidity bias={bias.value} | BSL={bsl_level:.2f} SSL={ssl_level:.2f} | "
                f"stop_hunt_prob={stop_hunt_prob:.2f} | active_unconfirmed={active_unconfirmed}"
            ),
        )

    def _technical_report(self, payload: dict[str, Any]) -> TechnicalReport:
        tf_data = {k: TimeframeSnapshot.model_validate(v) for k, v in payload["timeframe_data"].items()}
        override = payload.get("technical_override", {})
        tf_analysis: dict[str, TimeframeTechnicals] = {}
        bullish_votes = 0
        bearish_votes = 0

        for key in ("D1", "H4", "H1", "M15"):
            snap = tf_data[key]
            ema20 = snap.ema_20 or snap.close
            ema50 = snap.ema_50 or snap.open
            ema200 = snap.ema_200 or snap.low
            if ema20 > ema50 >= ema200 and snap.close >= ema20:
                bias = BiasDirection.BULLISH
                ema_stack = "bullish_stack"
                struct = "BOS_BULL"
                bullish_votes += 1
            elif ema20 < ema50 <= ema200 and snap.close <= ema20:
                bias = BiasDirection.BEARISH
                ema_stack = "bearish_stack"
                struct = "BOS_BEAR"
                bearish_votes += 1
            elif snap.close > snap.open:
                bias = BiasDirection.BULLISH
                ema_stack = "mixed"
                struct = "CHOCH_BULL"
                bullish_votes += 0.5
            elif snap.close < snap.open:
                bias = BiasDirection.BEARISH
                ema_stack = "mixed"
                struct = "CHOCH_BEAR"
                bearish_votes += 0.5
            else:
                bias = BiasDirection.NEUTRAL
                ema_stack = "mixed"
                struct = "RANGE"

            hist = snap.macd_histogram or 0.0
            macd_state = (
                "bullish_momentum" if hist > 0 else ("bearish_momentum" if hist < 0 else "neutral")
            )
            tf_analysis[key] = TimeframeTechnicals(
                timeframe=Timeframe(key),
                trend_bias=bias,
                structure_event=struct,
                rsi_14=snap.rsi_14 if snap.rsi_14 is not None else 50.0,
                macd_state=macd_state,
                ema_alignment=ema_stack,
            )

        if "overall_bias" in override:
            overall_bias = BiasDirection(override["overall_bias"])
        elif bullish_votes > bearish_votes + 0.5:
            overall_bias = BiasDirection.BULLISH
        elif bearish_votes > bullish_votes + 0.5:
            overall_bias = BiasDirection.BEARISH
        else:
            overall_bias = BiasDirection.NEUTRAL

        alignment_ratio = max(bullish_votes, bearish_votes) / 4.0
        confidence = float(override.get("confidence", round(min(0.92, max(0.35, alignment_ratio)), 2)))

        m15 = tf_data["M15"]
        entry = round(float(override.get("entry_price", m15.close)), 2)
        atr = max(2.0, m15.atr_14)

        if overall_bias == BiasDirection.BULLISH:
            action = TradeAction(override.get("action", TradeAction.BUY.value))
            sl = round(float(override.get("stop_loss", entry - atr * 1.4)), 2)
            # Ensure room for 1:2+ R:R even AFTER ATR SL buffer is applied in risk_node
            tp = round(float(override.get("take_profit", entry + atr * 5.2)), 2)
        elif overall_bias == BiasDirection.BEARISH:
            action = TradeAction(override.get("action", TradeAction.SELL.value))
            sl = round(float(override.get("stop_loss", entry + atr * 1.4)), 2)
            tp = round(float(override.get("take_profit", entry - atr * 5.2)), 2)
        else:
            action = TradeAction.HOLD
            sl = None
            tp = None

        expected_rr = None
        if sl is not None and tp is not None and abs(entry - sl) > 0:
            expected_rr = round(abs(tp - entry) / abs(entry - sl), 2)

        return TechnicalReport(
            timeframe_analysis=tf_analysis,
            overall_bias=overall_bias,
            confidence=confidence,
            bos_choch_summary=f"D1/H4/H1/M15 alignment favors {overall_bias.value} ({max(bullish_votes, bearish_votes):.1f}/4).",
            rsi_14=m15.rsi_14 if m15.rsi_14 is not None else 50.0,
            macd_summary=f"M15 MACD histogram={m15.macd_histogram or 0.0:+.2f}",
            ema_20_50_200_alignment=tf_analysis["H1"].ema_alignment,
            key_support_levels=[round(m15.low - atr, 2), round(tf_data["H1"].low, 2)],
            key_resistance_levels=[round(m15.high + atr, 2), round(tf_data["H4"].high, 2)],
            proposed_setup=ProposedTradeSetup(
                action=action,
                entry_price=entry if action != TradeAction.HOLD else None,
                stop_loss=sl,
                take_profit=tp,
                expected_rr=expected_rr,
                invalidation_notes="Setup invalidated on H1 close beyond structural stop loss.",
            ),
            confluence_score=round(min(1.0, (confidence + alignment_ratio) / 2.0), 2),
            summary=(
                f"MTF bias={overall_bias.value} (conf={confidence:.2f}) | action={action.value} "
                f"entry={entry:.2f} sl={sl} tp={tp} rr={expected_rr}"
            ),
        )

    def _sentiment_report(self, payload: dict[str, Any]) -> SentimentReport:
        macro = MacroInputs.model_validate(payload["macro_inputs"])
        # Inverse correlation: falling DXY & falling US10Y real yields are bullish for XAU/USD
        dxy_score = max(-1.0, min(1.0, -macro.dxy_change_pct * 1.4))
        yield_score = max(-1.0, min(1.0, -macro.us10y_change_bps / 12.0))
        safe_haven = len(macro.geopolitical_alerts) > 0
        geo_boost = 0.25 if safe_haven else 0.0

        headline_text = " ".join(macro.news_headlines).lower()
        news_adj = 0.0
        for word in ("dovish", "cut", "soft cpi", "weak payroll", "safe-haven", "rally", "easing"):
            if word in headline_text:
                news_adj += 0.18
        for word in ("hawkish", "hike", "hot cpi", "strong nfp", "yields surge", "selloff", "tightening"):
            if word in headline_text:
                news_adj -= 0.18

        score = round(max(-1.0, min(1.0, 0.4 * dxy_score + 0.4 * yield_score + geo_boost + news_adj)), 3)

        if score >= 0.15:
            bias = BiasDirection.BULLISH
        elif score <= -0.15:
            bias = BiasDirection.BEARISH
        else:
            bias = BiasDirection.NEUTRAL

        dxy_bias = (
            BiasDirection.BULLISH
            if macro.dxy_change_pct <= -0.1
            else (BiasDirection.BEARISH if macro.dxy_change_pct >= 0.1 else BiasDirection.NEUTRAL)
        )
        yield_trend = (
            "falling" if macro.us10y_change_bps < -1.0 else ("rising" if macro.us10y_change_bps > 1.0 else "flat")
        )
        confidence = round(min(0.95, max(0.35, 0.40 + abs(score) * 0.60)), 2)

        drivers = [
            f"DXY {macro.dxy_level:.2f} ({macro.dxy_change_pct:+.2f}%)",
            f"US10Y real yield {macro.us10y_real_yield_pct:.2f}% ({macro.us10y_change_bps:+.1f} bps)",
        ]
        if safe_haven:
            drivers.append(f"Geopolitical safe-haven bid: {macro.geopolitical_alerts[0]}")
        drivers.extend(macro.news_headlines[:2])

        return SentimentReport(
            dxy_correlation_bias=dxy_bias,
            us10y_real_yield_trend=yield_trend,
            macro_news_sentiment_score=score,
            geopolitical_safe_haven_flag=safe_haven,
            directional_bias=bias,
            confidence=confidence,
            key_drivers=drivers,
            summary=(
                f"Sentiment bias={bias.value} (score={score:+.2f}, conf={confidence:.2f}) | "
                f"DXY={dxy_bias.value} | US10Y={yield_trend} | safe_haven={safe_haven}"
            ),
        )

    def _risk_plan(self, payload: dict[str, Any]) -> RiskPlan:
        setup = payload["proposed_setup"]
        account = AccountState.model_validate(payload["account_state"])
        return compute_deterministic_risk_plan(
            action=TradeAction(setup["action"]),
            entry_price=setup.get("entry_price"),
            raw_stop_loss=setup.get("stop_loss"),
            take_profit=setup.get("take_profit"),
            m15_atr_14=float(payload["m15_atr_14"]),
            account=account,
            settings=self.settings,
        )


class XaiStructuredLLM:
    """Optional xAI (Grok) structured adapter using xai-sdk when installed or OpenAI-compatible HTTP API."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.api_key = (settings.xai_api_key or "").strip()
        self.model = settings.xai_model or "grok-3-mini"

    async def invoke_structured(
        self,
        *,
        node_name: str,
        system_prompt: str,
        payload: dict[str, Any],
        schema: type[SchemaT],
    ) -> SchemaT:
        prompt = (
            f"Analyze this {node_name} snapshot for XAU/USD and reply with ONLY valid JSON "
            f"matching {schema.__name__} schema:\n{json.dumps(schema.model_json_schema())}\n\n"
            f"Input:\n{json.dumps(payload, indent=2)}"
        )
        # Prefer xai_sdk when installed (pip install -e ".[xai]")
        try:
            import xai_sdk  # type: ignore[import-not-found]

            client = xai_sdk.AsyncClient(api_key=self.api_key)
            chat = client.chat.create(model=self.model)
            chat.append(xai_sdk.chat.system(system_prompt))
            chat.append(xai_sdk.chat.user(prompt))
            response = await chat.sample()
            return schema.model_validate_json(response.content)
        except ImportError:
            pass

        # Lightweight HTTPS fallback via xAI OpenAI-compatible endpoint
        import httpx

        async with httpx.AsyncClient(timeout=self.settings.llm_request_timeout_seconds) as client:
            resp = await client.post(
                "https://api.x.ai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "temperature": self.settings.llm_temperature,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return schema.model_validate_json(content)


class OllamaStructuredLLM:
    """Optional local Ollama adapter using its OpenAI-compatible `/v1/chat/completions` JSON API.

    Gracefully falls back to `MockStructuredLLM` if the local Ollama server is unreachable.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: Any | None = None,
    ) -> None:
        self.settings = settings
        self.base_url = (settings.ollama_base_url or "http://localhost:11434/v1").rstrip("/")
        self.model = (settings.ollama_model or "llama3.2:3b").strip()
        self._transport = transport
        self._fallback = MockStructuredLLM(settings)

    async def invoke_structured(
        self,
        *,
        node_name: str,
        system_prompt: str,
        payload: dict[str, Any],
        schema: type[SchemaT],
    ) -> SchemaT:
        import logging

        import httpx

        prompt = (
            f"Analyze this {node_name} snapshot for XAU/USD and reply with ONLY valid JSON "
            f"matching {schema.__name__} schema:\n{json.dumps(schema.model_json_schema())}\n\n"
            f"Input:\n{json.dumps(payload, indent=2)}"
        )
        endpoint = f"{self.base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.llm_request_timeout_seconds,
                transport=self._transport,
            ) as client:
                resp = await client.post(
                    endpoint,
                    headers={"Content-Type": "application/json"},
                    json={
                        "model": self.model,
                        "temperature": self.settings.llm_temperature,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": prompt},
                        ],
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except (httpx.HTTPError, OSError) as exc:
            logging.getLogger(__name__).warning(
                "Ollama endpoint %s unreachable (%s); falling back gracefully to MockStructuredLLM.",
                endpoint,
                type(exc).__name__,
            )
            return await self._fallback.invoke_structured(
                node_name=node_name,
                system_prompt=system_prompt,
                payload=payload,
                schema=schema,
            )

        content = data["choices"][0]["message"]["content"]
        return schema.model_validate_json(content)


def get_structured_llm(settings: Settings | None = None) -> StructuredAgentLLM:
    """Return configured structured LLM client (defaults to MockStructuredLLM)."""
    cfg = settings or get_settings()
    if cfg.llm_provider == "mock":
        return MockStructuredLLM(cfg)
    if cfg.llm_provider == "ollama":
        return OllamaStructuredLLM(cfg)
    if cfg.llm_provider == "xai":
        if not (cfg.xai_api_key or "").strip():
            import logging

            logging.getLogger(__name__).warning(
                "LLM_PROVIDER=xai requested but XAI_API_KEY is unset; falling back gracefully to MockStructuredLLM."
            )
            return MockStructuredLLM(cfg)
        return XaiStructuredLLM(cfg)
    return LangChainStructuredLLM(cfg)
