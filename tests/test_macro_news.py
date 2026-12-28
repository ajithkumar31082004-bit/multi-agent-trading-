"""Unit tests for optional TTL-cached NewsAPI + Alpha Vantage MacroNewsEnricher."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from xauusd_trading.config import Settings
from xauusd_trading.feeds.macro_news import MacroNewsEnricher, extract_geopolitical_alerts
from xauusd_trading.streaming import create_streaming_app


@pytest.mark.asyncio
async def test_enricher_disabled_makes_no_calls():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    cfg = Settings(newsapi_key=None, alpha_vantage_api_key=None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        enricher = MacroNewsEnricher(cfg, client=client)
        assert not enricher.enabled
        base = {
            "dxy_level": 103.5,
            "dxy_change_pct": -0.2,
            "us10y_real_yield_pct": 1.85,
            "us10y_change_bps": -3.0,
            "news_headlines": ["Base headline"],
            "geopolitical_alerts": [],
        }
        result = await enricher.enrich_macro_inputs(base)
        assert result == base
        assert calls == 0
        assert enricher.status()["enabled"] is False


@pytest.mark.asyncio
async def test_newsapi_header_auth_geo_alerts_and_ttl_cache():
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "articles": [
                    {
                        "title": "Gold jumps on Middle East conflict escalation",
                        "source": {"name": "Reuters"},
                    },
                    {"title": "[Removed]", "source": {"name": "Removed"}},
                    {
                        "title": "Federal Reserve signals patience before next rate cut",
                        "source": {"name": "Bloomberg"},
                    },
                    {
                        "title": "Gold jumps on Middle East conflict escalation",
                        "source": {"name": "Reuters"},
                    },
                ],
            },
        )

    cfg = Settings(newsapi_key="test-news-secret", newsapi_cache_ttl_seconds=1200)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        enricher = MacroNewsEnricher(cfg, client=client)
        merged1 = await enricher.enrich_macro_inputs(
            {"dxy_level": 103.0, "dxy_change_pct": -0.3, "us10y_real_yield_pct": 1.8, "us10y_change_bps": -4.0}
        )
        merged2 = await enricher.enrich_macro_inputs(
            {"dxy_level": 103.0, "dxy_change_pct": -0.3, "us10y_real_yield_pct": 1.8, "us10y_change_bps": -4.0}
        )

    # Cached across calls within TTL
    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req.headers.get("X-Api-Key") == "test-news-secret"
    assert "test-news-secret" not in str(req.url)

    assert len(merged1["news_headlines"]) == 2
    assert merged1["news_headlines"] == merged2["news_headlines"]
    assert merged1["geopolitical_alerts"] == [
        "Gold jumps on Middle East conflict escalation (Reuters)"
    ]
    assert "test-news-secret" not in str(enricher.status())


@pytest.mark.asyncio
async def test_alpha_vantage_yield_delta_sentiment_and_secret_redaction():
    def handler(request: httpx.Request) -> httpx.Response:
        fn = request.url.params.get("function")
        if fn == "TREASURY_YIELD":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"date": "2026-12-27", "value": "."},
                        {"date": "2026-12-26", "value": "4.20"},
                        {"date": "2026-12-25", "value": "4.25"},
                    ]
                },
            )
        if fn == "NEWS_SENTIMENT":
            return httpx.Response(
                200,
                json={
                    "feed": [
                        {
                            "title": "Treasury yields dip as tariff fears lift gold",
                            "source": "CNBC",
                            "overall_sentiment_score": 0.42,
                        },
                        {
                            "title": "Dollar softens ahead of US CPI",
                            "source": "MarketWatch",
                            "overall_sentiment_score": 0.18,
                        },
                    ]
                },
            )
        return httpx.Response(404)

    cfg = Settings(alpha_vantage_api_key="test-av-secret", alpha_vantage_cache_ttl_seconds=14400)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        enricher = MacroNewsEnricher(cfg, client=client)
        merged = await enricher.enrich_macro_inputs(
            {
                "dxy_level": 103.4,
                "dxy_change_pct": -0.25,
                "us10y_real_yield_pct": 1.88,
                "us10y_change_bps": 0.0,
            }
        )

    # Nominal 10Y delta updated, while TIPS real yield field is preserved untouched
    assert merged["us10y_real_yield_pct"] == 1.88
    assert merged["us10y_change_bps"] == -5.0
    assert merged["geopolitical_alerts"] == [
        "Treasury yields dip as tariff fears lift gold (CNBC)"
    ]
    st = enricher.status()
    assert st["us10y_nominal_yield_pct"] == 4.2
    assert st["alpha_vantage_sentiment_score"] == 0.3
    assert "test-av-secret" not in str(st)


@pytest.mark.asyncio
async def test_alpha_vantage_rate_limit_and_error_redaction():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        fn = request.url.params.get("function")
        if fn == "TREASURY_YIELD":
            return httpx.Response(200, json={"Note": "Thank you for using Alpha Vantage! Rate limit."})
        raise httpx.ConnectError(f"failed calling {request.url}")

    cfg = Settings(alpha_vantage_api_key="super-secret-av", alpha_vantage_cache_ttl_seconds=14400)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        enricher = MacroNewsEnricher(cfg, client=client)
        base = {
            "dxy_level": 104.0,
            "dxy_change_pct": 0.0,
            "us10y_real_yield_pct": 1.9,
            "us10y_change_bps": 1.2,
            "news_headlines": ["Keep me"],
            "geopolitical_alerts": [],
        }
        merged = await enricher.enrich_macro_inputs(base)

    assert calls == 1
    assert merged["news_headlines"] == ["Keep me"]
    assert merged["us10y_change_bps"] == 1.2
    st = enricher.status()
    assert st["last_error"] is not None
    assert "super-secret-av" not in st["last_error"]


def test_health_exposes_non_secret_macro_enrichment_status():
    cfg = Settings(
        paper_trading=True,
        llm_provider="mock",
        feed_provider="none",
        newsapi_key="never-expose-news",
        alpha_vantage_api_key="never-expose-av",
    )
    app = create_streaming_app(settings=cfg)
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["macro_enrichment"]["enabled"] is True
    assert body["macro_enrichment"]["newsapi_enabled"] is True
    assert body["macro_enrichment"]["alpha_vantage_enabled"] is True
    assert "never-expose-news" not in resp.text
    assert "never-expose-av" not in resp.text


def test_extract_geopolitical_alerts_caps_results():
    items = [f"Sanction crisis update {i}" for i in range(10)]
    assert len(extract_geopolitical_alerts(items)) == 6
