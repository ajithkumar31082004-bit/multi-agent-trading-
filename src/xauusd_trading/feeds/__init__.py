"""Feed adapter factory selecting OANDA v20 Practice or MT5 Demo via FEED_PROVIDER."""

from __future__ import annotations

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.feeds.base import FeedHealth, MarketFeedAdapter, MarketTick
from xauusd_trading.feeds.macro_news import MacroEnrichmentStatus, MacroNewsEnricher
from xauusd_trading.feeds.mt5 import MT5MarketFeedAdapter
from xauusd_trading.feeds.oanda import OandaMarketFeedAdapter


def get_market_feed_adapter(settings: Settings | None = None) -> MarketFeedAdapter | None:
    """Return configured live market feed adapter, or None when FEED_PROVIDER=none."""
    cfg = settings or get_settings()
    provider = cfg.feed_provider.lower()
    if provider == "oanda":
        return OandaMarketFeedAdapter(cfg)
    if provider == "mt5":
        return MT5MarketFeedAdapter(cfg)
    return None


__all__ = [
    "MarketTick",
    "FeedHealth",
    "MarketFeedAdapter",
    "MacroEnrichmentStatus",
    "MacroNewsEnricher",
    "OandaMarketFeedAdapter",
    "MT5MarketFeedAdapter",
    "get_market_feed_adapter",
]
