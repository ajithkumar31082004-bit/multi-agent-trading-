-- =============================================================================
-- XAU/USD 6-Agent Trading Dashboard — Supabase Schema, Immutability & RLS
-- =============================================================================
-- Safe to run multiple times (idempotent migration).

create extension if not exists pgcrypto;

-- -----------------------------------------------------------------------------
-- 1. Append-only Audit Logs Table
-- -----------------------------------------------------------------------------
create table if not exists public.audit_logs (
  id uuid primary key default gen_random_uuid(),
  seq bigint generated always as identity unique,
  ts timestamptz not null default now(),
  source text not null,
  severity text not null check (severity in ('INFO', 'WARN', 'CRITICAL', 'VETO')),
  event_type text not null,
  summary text not null,
  payload jsonb not null default '{}'::jsonb
);

create index if not exists idx_audit_logs_seq_desc on public.audit_logs (seq desc);
create index if not exists idx_audit_logs_ts_desc on public.audit_logs (ts desc);
create index if not exists idx_audit_logs_severity on public.audit_logs (severity, ts desc);

-- Database-enforced append-only immutability: block UPDATE and DELETE unconditionally
create or replace function public.prevent_audit_log_mutation()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  raise exception 'public.audit_logs is append-only; % operations are prohibited.', tg_op
    using errcode = '42501';
end;
$$;

revoke execute on function public.prevent_audit_log_mutation() from public, anon, authenticated;

drop trigger if exists trg_audit_logs_immutable on public.audit_logs;
create trigger trg_audit_logs_immutable
  before update or delete on public.audit_logs
  for each row
  execute function public.prevent_audit_log_mutation();

-- -----------------------------------------------------------------------------
-- 2. Agent Snapshots (Latest Status Row per Agent)
-- -----------------------------------------------------------------------------
create table if not exists public.agent_snapshots (
  id text primary key,
  name text not null default '',
  role text not null,
  status text not null check (
    status in (
      'IDLE',
      'ANALYZING',
      'SIGNAL_LONG',
      'SIGNAL_SHORT',
      'APPROVED',
      'VETOED',
      'ERROR',
      'STALE'
    )
  ),
  confidence numeric(5, 4) check (confidence is null or (confidence >= 0 and confidence <= 1)),
  last_message text not null default '',
  latency_ms integer check (latency_ms is null or latency_ms >= 0),
  updated_at timestamptz not null default now()
);

-- -----------------------------------------------------------------------------
-- 3. Veto Gate State (Single-Row Table)
-- -----------------------------------------------------------------------------
create table if not exists public.veto_gate_state (
  id boolean primary key default true check (id = true),
  active boolean not null default true,
  status text not null default 'OPEN' check (status in ('OPEN', 'VETOED', 'COOLDOWN')),
  rule_id text,
  reason text,
  triggered_by text,
  threshold text,
  observed_value text,
  cooldown_until timestamptz,
  updated_at timestamptz not null default now()
);

insert into public.veto_gate_state (id, active, status)
values (true, true, 'OPEN')
on conflict (id) do nothing;

-- -----------------------------------------------------------------------------
-- 4. Row Level Security (RLS) & Least-Privilege Grants
-- -----------------------------------------------------------------------------
alter table public.audit_logs enable row level security;
alter table public.agent_snapshots enable row level security;
alter table public.veto_gate_state enable row level security;

-- Revoke mutating privileges from public/anon/authenticated roles explicitly
revoke all on public.audit_logs from anon, authenticated;
revoke all on public.agent_snapshots from anon, authenticated;
revoke all on public.veto_gate_state from anon, authenticated;

grant select on public.audit_logs to authenticated;
grant select on public.agent_snapshots to authenticated;
grant select on public.veto_gate_state to authenticated;

grant select, insert on public.audit_logs to service_role;
grant usage, select on sequence public.audit_logs_seq_seq to service_role;
grant select, insert, update on public.agent_snapshots to service_role;
grant select, insert, update on public.veto_gate_state to service_role;

-- Read-only dashboard SELECT policies (authenticated role)
drop policy if exists audit_logs_read_authenticated on public.audit_logs;
create policy audit_logs_read_authenticated
  on public.audit_logs
  for select
  to authenticated
  using (true);

drop policy if exists agent_snapshots_read_authenticated on public.agent_snapshots;
create policy agent_snapshots_read_authenticated
  on public.agent_snapshots
  for select
  to authenticated
  using (true);

drop policy if exists veto_gate_state_read_authenticated on public.veto_gate_state;
create policy veto_gate_state_read_authenticated
  on public.veto_gate_state
  for select
  to authenticated
  using (true);

-- Backend write policies (service_role only)
drop policy if exists audit_logs_insert_service on public.audit_logs;
create policy audit_logs_insert_service
  on public.audit_logs
  for insert
  to service_role
  with check (true);

drop policy if exists agent_snapshots_insert_service on public.agent_snapshots;
create policy agent_snapshots_insert_service
  on public.agent_snapshots
  for insert
  to service_role
  with check (true);

drop policy if exists agent_snapshots_update_service on public.agent_snapshots;
create policy agent_snapshots_update_service
  on public.agent_snapshots
  for update
  to service_role
  using (true)
  with check (true);

drop policy if exists veto_gate_state_insert_service on public.veto_gate_state;
create policy veto_gate_state_insert_service
  on public.veto_gate_state
  for insert
  to service_role
  with check (true);

drop policy if exists veto_gate_state_update_service on public.veto_gate_state;
create policy veto_gate_state_update_service
  on public.veto_gate_state
  for update
  to service_role
  using (true)
  with check (true);

-- Note: To allow unauthenticated public read-only demo dashboards with anon key,
-- explicitly grant SELECT to anon and add matching `for select to anon using (true)` policies.
-- Never grant INSERT, UPDATE, or DELETE to anon or authenticated.

-- -----------------------------------------------------------------------------
-- 5. Enable Supabase Realtime on Live Snapshot Tables (Read-Only Fallback)
-- -----------------------------------------------------------------------------
do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    begin
      alter publication supabase_realtime add table public.agent_snapshots;
    exception when duplicate_object then null;
    end;
    begin
      alter publication supabase_realtime add table public.veto_gate_state;
    exception when duplicate_object then null;
    end;
  end if;
end $$;
