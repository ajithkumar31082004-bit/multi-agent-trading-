"""Feed adapter factory selecting OANDA v20 Practice or MT5 Demo via FEED_PROVIDER."""

from __future__ import annotations

from xauusd_trading.config import Settings, get_settings
from xauusd_trading.feeds.base import FeedHealth, MarketFeedAdapter, MarketTick
from xauusd_trading.feeds.candle_aggregator import CandleCloseAggregator
from xauusd_trading.feeds.macro_news import MacroEnrichmentStatus, MacroNewsEnricher
from xauusd_trading.feeds.mt5 import MT5MarketFeedAdapter
from xauusd_trading.feeds.oanda import OandaMarketFeedAdapter
from xauusd_trading.feeds.zcash_ws_feed import (
    ZcashFeedHealth,
    ZcashPublicWsFeed,
    ZcashTick,
)


def get_market_feed_adapter(settings: Settings | None = None) -> MarketFeedAdapter | None:
    """Return configured live market feed adapter, or None when FEED_PROVIDER=none."""
    cfg = settings or get_settings()
    provider = cfg.feed_provider.lower()
    if provider == "oanda":
        return OandaMarketFeedAdapter(cfg)
    if provider == "mt5":
        return MT5MarketFeedAdapter(cfg)
    return None


def get_zcash_ws_feed(settings: Settings | None = None) -> ZcashPublicWsFeed | None:
    """Return public 24/7 ZEC/USDT WebSocket feed when enabled in settings."""
    cfg = settings or get_settings()
    if not cfg.zcash_live_feed_enabled or cfg.zcash_feed_provider.lower() == "none":
        return None
    return ZcashPublicWsFeed(
        provider=cfg.zcash_feed_provider,
        symbol=cfg.zcash_feed_symbol,
        min_emit_interval_seconds=cfg.zcash_feed_min_interval_seconds,
        stale_tick_seconds=cfg.zcash_stale_tick_seconds,
        enabled=True,
    )


__all__ = [
    "MarketTick",
    "FeedHealth",
    "MarketFeedAdapter",
    "CandleCloseAggregator",
    "MacroEnrichmentStatus",
    "MacroNewsEnricher",
    "OandaMarketFeedAdapter",
    "MT5MarketFeedAdapter",
    "ZcashTick",
    "ZcashFeedHealth",
    "ZcashPublicWsFeed",
    "get_market_feed_adapter",
    "get_zcash_ws_feed",
]
