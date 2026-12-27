"""Unit tests for Pydantic v2 schemas and TradingStateModel."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from xauusd_trading.mocks import make_base_xauusd_state
from xauusd_trading.schemas import (
    BiasDirection,
    PriceZone,
    SentimentReport,
    Timeframe,
    TimeframeSnapshot,
    TradingStateModel,
)


def test_timeframe_snapshot_rejects_invalid_ohlc():
    with pytest.raises(ValidationError):
        TimeframeSnapshot(
            timeframe=Timeframe.M15,
            open=2680.0,
            high=2675.0,  # invalid: high < open
            low=2670.0,
            close=2672.0,
            volume=1000.0,
            spread=2.0,
            atr_14=4.0,
        )


def test_price_zone_rejects_inverted_bounds():
    with pytest.raises(ValidationError):
        PriceZone(
            zone_type="FVG_BULLISH",
            timeframe=Timeframe.M15,
            low=2690.0,
            high=2680.0,
        )


def test_sentiment_score_bounds():
    with pytest.raises(ValidationError):
        SentimentReport(
            dxy_correlation_bias=BiasDirection.BULLISH,
            us10y_real_yield_trend="falling",
            macro_news_sentiment_score=1.5,  # out of [-1.0, 1.0]
            directional_bias=BiasDirection.BULLISH,
            confidence=0.8,
            summary="invalid",
        )


def test_trading_state_model_accepts_mock_payload():
    state = make_base_xauusd_state()
    model = TradingStateModel.model_validate(state)
    assert model.symbol == "XAU/USD"
    assert set(model.timeframe_data.keys()) == {"M15", "H1", "H4", "D1"}
