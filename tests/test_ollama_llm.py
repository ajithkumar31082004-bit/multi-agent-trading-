"""Unit tests for the optional LLM_PROVIDER=ollama OpenAI-compatible HTTP JSON adapter."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from xauusd_trading.config import Settings
from xauusd_trading.llm import OllamaStructuredLLM, get_structured_llm
from xauusd_trading.schemas import BiasDirection, SentimentReport


def _sample_sentiment_payload() -> dict:
    return {
        "macro_inputs": {
            "dxy_level": 103.5,
            "dxy_change_pct": -0.45,
            "us10y_real_yield_pct": 1.82,
            "us10y_change_bps": -5.5,
            "news_headlines": ["Soft CPI boosts gold rally"],
            "geopolitical_alerts": [],
        }
    }


def test_ollama_settings_defaults_and_factory():
    cfg = Settings(llm_provider="ollama")
    assert cfg.ollama_base_url == "http://localhost:11434/v1"
    assert cfg.ollama_model == "llama3.2:3b"
    client = get_structured_llm(cfg)
    assert isinstance(client, OllamaStructuredLLM)
    assert client.base_url == "http://localhost:11434/v1"
    assert client.model == "llama3.2:3b"


async def test_ollama_invoke_structured_parses_mocked_json_response():
    captured: dict = {}
    expected = SentimentReport(
        dxy_correlation_bias=BiasDirection.BULLISH,
        us10y_real_yield_trend="falling",
        macro_news_sentiment_score=0.62,
        geopolitical_safe_haven_flag=False,
        directional_bias=BiasDirection.BULLISH,
        confidence=0.81,
        key_drivers=["DXY falling", "Soft CPI print"],
        summary="Mocked Ollama bullish sentiment report.",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": expected.model_dump_json()}}]},
        )

    cfg = Settings(
        llm_provider="ollama",
        ollama_base_url="http://localhost:11434/v1/",  # trailing slash normalized
        ollama_model="qwen2.5-coder:7b",
        llm_temperature=0.0,
    )
    adapter = OllamaStructuredLLM(cfg, transport=httpx.MockTransport(handler))
    result = await adapter.invoke_structured(
        node_name="sentiment_node",
        system_prompt="Return valid SentimentReport JSON.",
        payload=_sample_sentiment_payload(),
        schema=SentimentReport,
    )

    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert captured["body"]["model"] == "qwen2.5-coder:7b"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["body"]["temperature"] == 0.0
    assert captured["body"]["messages"][0]["role"] == "system"
    assert result == expected


@pytest.mark.parametrize(
    "exc_cls",
    [httpx.ConnectError, httpx.ReadTimeout],
)
async def test_ollama_falls_back_gracefully_to_mock_when_unreachable(caplog, exc_cls):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc_cls("Ollama server unavailable", request=request)

    cfg = Settings(llm_provider="ollama")
    adapter = OllamaStructuredLLM(cfg, transport=httpx.MockTransport(handler))

    with caplog.at_level(logging.WARNING):
        result = await adapter.invoke_structured(
            node_name="sentiment_node",
            system_prompt="Return valid SentimentReport JSON.",
            payload=_sample_sentiment_payload(),
            schema=SentimentReport,
        )

    assert isinstance(result, SentimentReport)
    assert result.directional_bias == BiasDirection.BULLISH
    assert result.macro_news_sentiment_score > 0
    assert "falling back gracefully to MockStructuredLLM" in caplog.text
