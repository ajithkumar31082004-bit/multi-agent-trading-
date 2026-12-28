"""Optional, TTL-cached macro & news enrichment adapter (NewsAPI + Alpha Vantage).

Populates `macro_inputs` (`news_headlines`, `geopolitical_alerts`, and nominal
US10Y yield daily delta in bps) for `sentiment_node` without exhausting free-tier
rate limits or blocking WebSocket/graph execution.

Important boundaries:
- Disabled cleanly (zero network calls) when neither API key is set in `.env`.
- Never replaces `OANDA`/`MT5` live ticks for pricing or chart candles.
- Never modifies `macro_events`; `NEWS_BLACKOUT_VETO` stays strictly driven by
  structured high-impact economic calendar timestamps.
- Never logs or surfaces raw API keys or query strings containing credentials.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from xauusd_trading.config import Settings

logger = logging.getLogger(__name__)

NEWSAPI_EVERYTHING_URL = "https://newsapi.org/v2/everything"
ALPHA_VANTAGE_QUERY_URL = "https://www.alphavantage.co/query"

NEWSAPI_QUERY = (
    '(gold OR XAUUSD OR "Federal Reserve" OR "US CPI" OR '
    '"nonfarm payrolls" OR "treasury yield")'
)
GEO_SAFE_HAVEN_KEYWORDS = (
    "war",
    "conflict",
    "missile",
    "sanction",
    "tariff",
    "middle east",
    "geopolitical",
    "invasion",
    "strike",
    "escalation",
    "crisis",
    "ceasefire",
)

MAX_HEADLINES = 12
MAX_GEO_ALERTS = 6


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dedupe_preserve_order(items: list[str], *, limit: int) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        text = " ".join(str(raw).split()).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def extract_geopolitical_alerts(headlines: list[str], *, limit: int = MAX_GEO_ALERTS) -> list[str]:
    """Extract safe-haven / geopolitical headlines matching curated risk keywords."""
    alerts: list[str] = []
    for title in headlines:
        lower = title.lower()
        if any(kw in lower for kw in GEO_SAFE_HAVEN_KEYWORDS):
            alerts.append(title)
            if len(alerts) >= limit:
                break
    return alerts


class MacroEnrichmentStatus(BaseModel):
    """Non-secret operational telemetry exposed via FastAPI /health."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    newsapi_enabled: bool = False
    alpha_vantage_enabled: bool = False
    newsapi_last_fetch_utc: str | None = None
    alpha_vantage_last_fetch_utc: str | None = None
    cached_headlines: int = 0
    cached_geo_alerts: int = 0
    us10y_nominal_yield_pct: float | None = None
    us10y_change_bps: float | None = None
    alpha_vantage_sentiment_score: float | None = None
    last_error: str | None = None


class _NewsApiCache(BaseModel):
    headlines: list[str] = Field(default_factory=list)
    fetched_at_utc: str | None = None


class _AlphaVantageCache(BaseModel):
    headlines: list[str] = Field(default_factory=list)
    us10y_nominal_yield_pct: float | None = None
    us10y_change_bps: float | None = None
    sentiment_score: float | None = None
    fetched_at_utc: str | None = None


class MacroNewsEnricher:
    """Async, lock-guarded, TTL-cached enricher for Sentiment Agent `macro_inputs`."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._newsapi_key = (settings.newsapi_key or "").strip()
        self._av_key = (settings.alpha_vantage_api_key or "").strip()
        self._newsapi_ttl = float(settings.newsapi_cache_ttl_seconds)
        self._av_ttl = float(settings.alpha_vantage_cache_ttl_seconds)
        self._timeout = float(settings.macro_http_timeout_seconds)

        self._external_client = client
        self._client: httpx.AsyncClient | None = client
        self._lock = asyncio.Lock()

        self._news_cache = _NewsApiCache()
        self._news_fetched_mono: float | None = None
        self._av_cache = _AlphaVantageCache()
        self._av_fetched_mono: float | None = None
        self._last_error: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self._newsapi_key or self._av_key)

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._external_client is None:
            await self._client.aclose()
            self._client = None

    def _all_cached_headlines(self) -> list[str]:
        return _dedupe_preserve_order(
            [*self._news_cache.headlines, *self._av_cache.headlines],
            limit=MAX_HEADLINES,
        )

    def status(self) -> dict[str, Any]:
        """Return safe, secret-free telemetry for FastAPI /health."""
        headlines = self._all_cached_headlines()
        geo = extract_geopolitical_alerts(headlines)
        return MacroEnrichmentStatus(
            enabled=self.enabled,
            newsapi_enabled=bool(self._newsapi_key),
            alpha_vantage_enabled=bool(self._av_key),
            newsapi_last_fetch_utc=self._news_cache.fetched_at_utc,
            alpha_vantage_last_fetch_utc=self._av_cache.fetched_at_utc,
            cached_headlines=len(headlines),
            cached_geo_alerts=len(geo),
            us10y_nominal_yield_pct=self._av_cache.us10y_nominal_yield_pct,
            us10y_change_bps=self._av_cache.us10y_change_bps,
            alpha_vantage_sentiment_score=self._av_cache.sentiment_score,
            last_error=self._last_error,
        ).model_dump(mode="json")

    def _cache_fresh(self, fetched_mono: float | None, ttl_seconds: float, now_mono: float) -> bool:
        return fetched_mono is not None and (now_mono - fetched_mono) < ttl_seconds

    async def _refresh_newsapi(self, client: httpx.AsyncClient) -> None:
        resp = await client.get(
            NEWSAPI_EVERYTHING_URL,
            params={
                "q": NEWSAPI_QUERY,
                "language": "en",
                "sortBy": "publishedAt",
                "pageSize": 10,
            },
            # Send API key in header rather than URL query params to avoid leakage in logs/errors.
            headers={"X-Api-Key": self._newsapi_key, "Accept": "application/json"},
        )
        resp.raise_for_status()
        body = resp.json()
        if not isinstance(body, dict) or body.get("status") != "ok":
            code = body.get("code") if isinstance(body, dict) else "invalid_payload"
            raise ValueError(f"NewsAPI returned non-ok status ({code})")

        raw_articles = body.get("articles") or []
        headlines: list[str] = []
        for art in raw_articles:
            if not isinstance(art, dict):
                continue
            title = str(art.get("title") or "").strip()
            if not title or title == "[Removed]":
                continue
            src = art.get("source")
            src_name = str(src.get("name") or "").strip() if isinstance(src, dict) else ""
            headlines.append(f"{title} ({src_name})" if src_name else title)

        self._news_cache = _NewsApiCache(
            headlines=_dedupe_preserve_order(headlines, limit=10),
            fetched_at_utc=_utc_now(),
        )

    async def _refresh_alpha_vantage(self, client: httpx.AsyncClient) -> None:
        # 1) US 10-Year Nominal Treasury Yield (NOT TIPS real yield — kept distinct).
        yield_resp = await client.get(
            ALPHA_VANTAGE_QUERY_URL,
            params={
                "function": "TREASURY_YIELD",
                "interval": "daily",
                "maturity": "10year",
                "apikey": self._av_key,
            },
        )
        yield_resp.raise_for_status()
        yield_body = yield_resp.json()
        if not isinstance(yield_body, dict):
            raise ValueError("Alpha Vantage TREASURY_YIELD returned invalid payload")
        if any(k in yield_body for k in ("Note", "Information", "Error Message")):
            raise ValueError("Alpha Vantage TREASURY_YIELD rate-limited or rejected")

        valid_yields: list[float] = []
        for entry in yield_body.get("data") or []:
            if not isinstance(entry, dict):
                continue
            raw_val = entry.get("value")
            if raw_val in (None, "", "."):
                continue
            try:
                valid_yields.append(float(raw_val))
            except (TypeError, ValueError):
                continue
            if len(valid_yields) >= 2:
                break

        nominal_yield = self._av_cache.us10y_nominal_yield_pct
        change_bps = self._av_cache.us10y_change_bps
        if valid_yields:
            nominal_yield = round(valid_yields[0], 3)
            if len(valid_yields) >= 2:
                change_bps = round((valid_yields[0] - valid_yields[1]) * 100.0, 2)

        # 2) Macro / Monetary News Sentiment feed.
        sent_resp = await client.get(
            ALPHA_VANTAGE_QUERY_URL,
            params={
                "function": "NEWS_SENTIMENT",
                "topics": "economy_monetary,economy_macro,financial_markets",
                "sort": "LATEST",
                "limit": 10,
                "apikey": self._av_key,
            },
        )
        sent_resp.raise_for_status()
        sent_body = sent_resp.json()
        if not isinstance(sent_body, dict):
            raise ValueError("Alpha Vantage NEWS_SENTIMENT returned invalid payload")
        if any(k in sent_body for k in ("Note", "Information", "Error Message")):
            # Preserve valid yield update while avoiding overwriting cached headlines/score.
            self._av_cache = _AlphaVantageCache(
                headlines=self._av_cache.headlines,
                us10y_nominal_yield_pct=nominal_yield,
                us10y_change_bps=change_bps,
                sentiment_score=self._av_cache.sentiment_score,
                fetched_at_utc=_utc_now(),
            )
            raise ValueError("Alpha Vantage NEWS_SENTIMENT rate-limited or rejected")

        headlines: list[str] = []
        scores: list[float] = []
        for item in sent_body.get("feed") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            source = str(item.get("source") or "").strip()
            if title:
                headlines.append(f"{title} ({source})" if source else title)
            raw_score = item.get("overall_sentiment_score")
            if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
                scores.append(max(-1.0, min(1.0, float(raw_score))))

        avg_score = round(sum(scores) / len(scores), 3) if scores else self._av_cache.sentiment_score
        self._av_cache = _AlphaVantageCache(
            headlines=_dedupe_preserve_order(headlines, limit=10),
            us10y_nominal_yield_pct=nominal_yield,
            us10y_change_bps=change_bps,
            sentiment_score=avg_score,
            fetched_at_utc=_utc_now(),
        )

    async def refresh_if_stale(self) -> None:
        """Refresh NewsAPI and/or Alpha Vantage caches when expired, without raising."""
        if not self.enabled:
            return
        async with self._lock:
            now_mono = time.monotonic()
            client = self._ensure_client()
            errors: list[str] = []

            if self._newsapi_key and not self._cache_fresh(
                self._news_fetched_mono, self._newsapi_ttl, now_mono
            ):
                self._news_fetched_mono = now_mono
                try:
                    await self._refresh_newsapi(client)
                except httpx.HTTPStatusError as exc:
                    errors.append(f"newsapi: HTTP {exc.response.status_code}")
                except Exception as exc:
                    errors.append(f"newsapi: {type(exc).__name__}")

            if self._av_key and not self._cache_fresh(
                self._av_fetched_mono, self._av_ttl, now_mono
            ):
                self._av_fetched_mono = now_mono
                try:
                    await self._refresh_alpha_vantage(client)
                except httpx.HTTPStatusError as exc:
                    errors.append(f"alpha_vantage: HTTP {exc.response.status_code}")
                except Exception as exc:
                    # Do not log raw exception string (may contain query URL with apikey).
                    errors.append(f"alpha_vantage: {type(exc).__name__}")

            if errors:
                self._last_error = "; ".join(errors)
                logger.warning("MacroNewsEnricher partial/refresh failure: %s", self._last_error)
            else:
                self._last_error = None

    async def enrich_macro_inputs(
        self, base_macro_inputs: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Merge cached external headlines, geo alerts, and US10Y delta into macro_inputs.

        Preserves existing `dxy_level`, `dxy_change_pct`, and `us10y_real_yield_pct`
        (Alpha Vantage TREASURY_YIELD is nominal, not TIPS real yield).
        """
        merged: dict[str, Any] = {
            "dxy_level": 104.0,
            "dxy_change_pct": 0.0,
            "us10y_real_yield_pct": 1.9,
            "us10y_change_bps": 0.0,
            "news_headlines": [],
            "geopolitical_alerts": [],
        }
        if isinstance(base_macro_inputs, dict):
            merged.update(base_macro_inputs)

        if not self.enabled:
            return merged

        await self.refresh_if_stale()

        cached_headlines = self._all_cached_headlines()
        if cached_headlines:
            base_headlines = list(merged.get("news_headlines") or [])
            merged["news_headlines"] = _dedupe_preserve_order(
                [*cached_headlines, *base_headlines],
                limit=MAX_HEADLINES,
            )

        derived_geo = extract_geopolitical_alerts(cached_headlines)
        if derived_geo:
            base_geo = list(merged.get("geopolitical_alerts") or [])
            merged["geopolitical_alerts"] = _dedupe_preserve_order(
                [*derived_geo, *base_geo],
                limit=MAX_GEO_ALERTS,
            )

        if self._av_cache.us10y_change_bps is not None:
            merged["us10y_change_bps"] = self._av_cache.us10y_change_bps

        return merged
