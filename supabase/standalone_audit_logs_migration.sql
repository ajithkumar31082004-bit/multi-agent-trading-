-- =============================================================================
-- Standalone Minimal Audit Log Ledger (Alternative to 0001_trading_dashboard.sql)
-- =============================================================================
-- Use EITHER migrations 0001+0002 (recommended for the full React dashboard with
-- agent_snapshots, veto_gate_state, seq ordering, and Realtime) OR this minimal
-- standalone ledger on a fresh Supabase project. Do NOT run both on the same
-- database because both define public.audit_logs with different column shapes.

-- Enable immutability for the audit log
CREATE TABLE IF NOT EXISTS public.audit_logs (
    log_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id text NOT NULL,
    trace_id text NOT NULL,
    node_name text NOT NULL,
    status text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL DEFAULT clock_timestamp()
);

-- Ensure RLS is enabled
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;

-- Restrict mutations to service_role inserts only (no UPDATE/DELETE)
REVOKE ALL ON public.audit_logs FROM anon, authenticated;
GRANT SELECT ON public.audit_logs TO authenticated;
GRANT SELECT, INSERT ON public.audit_logs TO service_role;

DROP POLICY IF EXISTS audit_insert_only ON public.audit_logs;
CREATE POLICY audit_insert_only
    ON public.audit_logs
    FOR INSERT
    TO service_role
    WITH CHECK (true);

DROP POLICY IF EXISTS audit_select_authenticated ON public.audit_logs;
CREATE POLICY audit_select_authenticated
    ON public.audit_logs
    FOR SELECT
    TO authenticated
    USING (true);

-- Immutable trigger rejecting updates or deletions
CREATE OR REPLACE FUNCTION public.prevent_modification() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Audit logs are append-only and cannot be modified';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_immutable_audit ON public.audit_logs;
CREATE TRIGGER trg_immutable_audit
    BEFORE UPDATE OR DELETE ON public.audit_logs
    FOR EACH STATEMENT
    EXECUTE FUNCTION public.prevent_modification();
