"""Environment-backed configuration using Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the 6-agent XAU/USD LangGraph trading system."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # 1. Execution Mode (Safe Default: Paper Trading)
    paper_trading: bool = True
    broker_provider: Literal["paper", "mt5", "oanda", "ibkr"] = "paper"
    symbol: Literal["XAU/USD"] = "XAU/USD"

    # 2. LLM Provider
    llm_provider: Literal["mock", "openai", "anthropic", "google", "xai", "ollama"] = "mock"
    llm_model: str = "gpt-4o"
    llm_temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    llm_request_timeout_seconds: float = Field(default=25.0, gt=0.0)

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    google_api_key: str | None = None
    xai_api_key: str | None = None
    xai_model: str = "grok-3-mini"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.2:3b"

    # 3. Hard Risk Management & Capital Preservation
    account_equity_usd: float = Field(default=100_000.0, gt=0.0)
    max_risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=5.0)
    min_risk_reward_ratio: float = Field(default=2.0, ge=1.0)
    max_daily_drawdown_pct: float = Field(default=3.0, gt=0.0, le=15.0)
    max_consecutive_losses: int = Field(default=4, ge=1)
    max_concurrent_positions: int = Field(default=2, ge=1)
    atr_sl_buffer_multiplier: float = Field(default=0.5, ge=0.0, le=3.0)
    contract_size_oz: float = Field(default=100.0, gt=0.0)
    min_lot_size: float = Field(default=0.01, gt=0.0)
    lot_step: float = Field(default=0.01, gt=0.0)
    max_lot_size: float = Field(default=20.0, gt=0.0)

    # 4. Deterministic Veto Gate Thresholds
    max_spread_pips: float = Field(default=3.5, gt=0.0)
    max_slippage_pips: float = Field(default=2.0, ge=0.0)
    news_blackout_minutes: int = Field(default=30, ge=0)
    stale_data_seconds: int = Field(default=60, ge=1)
    confluence_conflict_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    block_thin_asian_liquidity: bool = True

    # 5. Orchestration, Checkpointing, Memory & Resilience
    checkpoint_backend: Literal["memory", "sqlite"] = "memory"
    checkpoint_sqlite_path: str = "./data/xauusd_checkpoints.sqlite"
    trade_memory_db_path: str = "./data/trade_memory.sqlite"
    enable_multi_strategy: bool = True
    strategy_registry_path: str = "./data/strategy_registry.json"
    strategy_overrides_json: str | None = None
    moon_phases_weight: float = Field(default=0.0, ge=0.0)
    near_news_risk_reduction_minutes: int = Field(default=120, ge=0)
    near_news_risk_multiplier: float = Field(default=0.5, gt=0.0, le=1.0)
    require_execution_entry_trigger: bool = True
    node_timeout_seconds: float = Field(default=30.0, gt=0.0)
    node_max_retries: int = Field(default=2, ge=0, le=5)
    node_retry_base_delay_seconds: float = Field(default=0.5, ge=0.0)

    # 6. Dashboard State Streaming (WebSocket & CORS)
    stream_host: str = "127.0.0.1"
    stream_port: int = Field(default=8000, ge=1, le=65535)
    stream_heartbeat_seconds: float = Field(default=15.0, gt=0.0)
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # 7. Live XAU/USD Market Feed Adapter (OANDA v20 Practice / MT5 Demo)
    feed_provider: Literal["none", "oanda", "mt5"] = "none"
    feed_stale_tick_seconds: float = Field(default=5.0, gt=0.0)
    mt5_poll_interval_ms: int = Field(default=250, ge=50, le=5000)

    # 7b. Optional Macro & News Enrichment (NewsAPI + Alpha Vantage, TTL-cached)
    newsapi_key: str | None = None
    alpha_vantage_api_key: str | None = None
    newsapi_cache_ttl_seconds: int = Field(default=1200, ge=60)
    alpha_vantage_cache_ttl_seconds: int = Field(default=14400, ge=300)
    macro_http_timeout_seconds: float = Field(default=8.0, gt=0.0)

    # 7c. Optional Telegram Alerts (safe no-op if unset)
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    # 7d. Isolated 8-Leg Zcash (ZEC) 75x Paper-Trading Desk
    zcash_paper_only: bool = True
    zcash_start_equity: float = Field(default=80.0, gt=0.0)
    zcash_leverage: int = Field(default=75, ge=1, le=125)
    zcash_turn_trigger_pct: float = Field(default=0.155, gt=0.0)
    zcash_pyramid_step_pct: float = Field(default=0.274, gt=0.0)
    zcash_single_leg_stop_pct: float = Field(default=0.465, gt=0.0)
    zcash_multi_leg_trail_pct: float = Field(default=0.543, gt=0.0)
    zcash_enable_taker_fee: bool = True
    zcash_taker_fee_pct: float = Field(default=0.05, ge=0.0)
    zcash_enable_slippage: bool = True
    zcash_slippage_pct: float = Field(default=0.02, ge=0.0)

    # 7e. Live Public 24/7 ZEC/USDT WebSocket Feed (zero API keys required)
    zcash_live_feed_enabled: bool = True
    zcash_feed_provider: Literal["auto", "binance", "binance_vision", "bybit", "okx", "none"] = "auto"
    zcash_feed_symbol: str = "ZECUSDT"
    zcash_feed_min_interval_seconds: float = Field(default=1.0, ge=0.1, le=60.0)
    zcash_stale_tick_seconds: float = Field(default=30.0, ge=1.0)

    # 7f. XAU/USD Candle-Close Auto-Evaluation Loop (PAPER_TRADING=true default)
    auto_eval_enabled: bool = True
    auto_eval_timeframe_minutes: int = Field(default=15, ge=1, le=240)

    # 8. Supabase Backend Persistence (secret / service_role key ONLY on backend!)
    supabase_url: str | None = None
    supabase_secret_key: str | None = None
    supabase_service_role_key: str | None = None
    supabase_jwks_url: str | None = None

    def effective_supabase_backend_key(self) -> str:
        """Return preferred backend Supabase key (new sb_secret_ first, then legacy service_role)."""
        return (self.supabase_secret_key or self.supabase_service_role_key or "").strip()

    # 9. Broker Credentials (used only when paper_trading=False or live feed enabled)
    oanda_api_token: str | None = None
    oanda_api_key: str | None = None
    oanda_account_id: str | None = None
    oanda_environment: Literal["practice", "live"] = "practice"

    mt5_login: str | None = None
    mt5_password: str | None = None
    mt5_server: str | None = None
    mt5_path: str | None = None
    mt5_bridge_url: str | None = None

    ibkr_host: str = "127.0.0.1"
    ibkr_port: int = 7497
    ibkr_client_id: int = 42

    def allowed_origins_list(self) -> list[str]:
        """Parse comma-separated CORS_ALLOWED_ORIGINS into a clean allowlist."""
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    def spread_pips_to_price(self, pips: float) -> float:
        """Convert XAU/USD pips to USD price delta (1 pip = $0.10)."""
        return round(pips * 0.10, 4)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
