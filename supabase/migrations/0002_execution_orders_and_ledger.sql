-- =============================================================================
-- Migration 0002: Immutable Execution Orders Ledger (pairs with 0001)
-- =============================================================================
-- Records every ExecutionOrder emitted by execution_node and veto_abort_node.
-- Safe to run multiple times (idempotent).

create table if not exists public.execution_orders (
  id uuid primary key default gen_random_uuid(),
  idempotency_key text not null unique,
  symbol text not null default 'XAU/USD',
  action text not null check (action in ('BUY', 'SELL', 'HOLD')),
  order_type text not null check (order_type in ('MARKET', 'LIMIT', 'STOP', 'NONE')),
  entry_price numeric(12, 2),
  stop_loss numeric(12, 2),
  take_profit numeric(12, 2),
  atr_buffer_usd numeric(8, 2),
  lot_size numeric(10, 2) not null default 0 check (lot_size >= 0),
  rr_ratio numeric(6, 2),
  risk_pct numeric(5, 3),
  mode text not null default 'dry-run' check (mode in ('dry-run', 'live')),
  broker_provider text not null default 'paper',
  broker_order_id text,
  broker_status text not null check (
    broker_status in ('FILLED', 'ACCEPTED', 'REJECTED', 'NO_TRADE', 'DUPLICATE_IGNORED')
  ),
  slippage_pips numeric(6, 2) not null default 0,
  summary text not null default '',
  created_at timestamptz not null default clock_timestamp()
);

create index if not exists idx_execution_orders_created_desc
  on public.execution_orders (created_at desc);

-- Append-only immutability trigger (statement-level, matches audit_logs posture)
create or replace function public.prevent_order_mutation()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  raise exception 'public.execution_orders is append-only; % operations are prohibited.', tg_op
    using errcode = '42501';
end;
$$;

revoke execute on function public.prevent_order_mutation() from public, anon, authenticated;

drop trigger if exists trg_immutable_orders on public.execution_orders;
create trigger trg_immutable_orders
  before update or delete on public.execution_orders
  for each statement
  execute function public.prevent_order_mutation();

-- RLS: authenticated read-only SELECT, service_role INSERT only
alter table public.execution_orders enable row level security;
revoke all on public.execution_orders from anon, authenticated;
grant select on public.execution_orders to authenticated;
grant select, insert on public.execution_orders to service_role;

drop policy if exists execution_orders_read_authenticated on public.execution_orders;
create policy execution_orders_read_authenticated
  on public.execution_orders
  for select
  to authenticated
  using (true);

drop policy if exists execution_orders_insert_service on public.execution_orders;
create policy execution_orders_insert_service
  on public.execution_orders
  for insert
  to service_role
  with check (true);
