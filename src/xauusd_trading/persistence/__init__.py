"""Persistence adapters for Supabase audit logs and snapshot state."""

from xauusd_trading.persistence.supabase_writer import SupabaseAsyncWriter

__all__ = ["SupabaseAsyncWriter"]
