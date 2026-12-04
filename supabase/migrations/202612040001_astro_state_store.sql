create table if not exists public.astro_knowledge_sync (
    key text primary key,
    payload jsonb not null,
    queued_at double precision not null
);

create table if not exists public.astro_device_credentials (
    device_id text primary key,
    secret text not null,
    user_id text not null,
    scopes jsonb not null,
    targets jsonb not null,
    actions jsonb not null,
    expires_at double precision not null
);

create table if not exists public.astro_device_nonces (
    device_id text not null,
    nonce text not null,
    seen_at double precision not null,
    primary key (device_id, nonce)
);

create table if not exists public.astro_rate_limits (
    subject text primary key,
    request_count integer not null,
    window_start double precision not null
);

create table if not exists public.astro_security_blocks (
    subject text primary key,
    reason text not null,
    blocked_until double precision not null,
    strikes integer not null,
    updated_at double precision not null
);

create table if not exists public.astro_security_alerts (
    id bigint generated always as identity primary key,
    severity text not null,
    subject text not null,
    event text not null,
    detail text not null,
    emailed boolean not null,
    created_at double precision not null
);

create table if not exists public.astro_code_findings (
    id bigint generated always as identity primary key,
    severity text not null,
    file text not null,
    line integer not null,
    rule text not null,
    detail text not null,
    created_at double precision not null
);

create table if not exists public.astro_audit_events (
    id bigint generated always as identity primary key,
    user_id text,
    device_id text,
    event text not null,
    detail text,
    created_at double precision not null
);

create table if not exists public.astro_conversation_messages (
    id bigint generated always as identity primary key,
    subject text not null,
    session_id text not null,
    role text not null,
    text text not null,
    created_at double precision not null
);

create index if not exists astro_conversation_lookup_idx
    on public.astro_conversation_messages (subject, session_id, id desc);
create index if not exists astro_conversation_expiry_idx
    on public.astro_conversation_messages (created_at);
create index if not exists astro_security_blocks_expiry_idx
    on public.astro_security_blocks (blocked_until);
create index if not exists astro_device_nonces_expiry_idx
    on public.astro_device_nonces (seen_at);
create index if not exists astro_device_credentials_expiry_idx
    on public.astro_device_credentials (expires_at);
create index if not exists astro_rate_limits_expiry_idx
    on public.astro_rate_limits (window_start);
create index if not exists astro_security_alerts_created_idx
    on public.astro_security_alerts (created_at desc);
create index if not exists astro_audit_events_created_idx
    on public.astro_audit_events (created_at desc);

alter table public.astro_knowledge enable row level security;
alter table public.astro_knowledge_sync enable row level security;
alter table public.astro_device_credentials enable row level security;
alter table public.astro_device_nonces enable row level security;
alter table public.astro_rate_limits enable row level security;
alter table public.astro_security_blocks enable row level security;
alter table public.astro_security_alerts enable row level security;
alter table public.astro_code_findings enable row level security;
alter table public.astro_audit_events enable row level security;
alter table public.astro_conversation_messages enable row level security;

revoke all on public.astro_knowledge, public.astro_knowledge_sync,
    public.astro_device_credentials, public.astro_device_nonces,
    public.astro_rate_limits, public.astro_security_blocks,
    public.astro_security_alerts, public.astro_code_findings,
    public.astro_audit_events, public.astro_conversation_messages
    from anon, authenticated;
grant all on public.astro_knowledge, public.astro_knowledge_sync,
    public.astro_device_credentials, public.astro_device_nonces,
    public.astro_rate_limits, public.astro_security_blocks,
    public.astro_security_alerts, public.astro_code_findings,
    public.astro_audit_events, public.astro_conversation_messages
    to service_role;
revoke all on sequence public.astro_security_alerts_id_seq,
    public.astro_code_findings_id_seq, public.astro_audit_events_id_seq,
    public.astro_conversation_messages_id_seq
    from anon, authenticated;
grant usage, select on sequence public.astro_security_alerts_id_seq,
    public.astro_code_findings_id_seq, public.astro_audit_events_id_seq,
    public.astro_conversation_messages_id_seq
    to service_role;

create or replace function public.astro_check_rate_limit(
    p_subject text,
    p_limit integer,
    p_window_seconds integer
) returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_now double precision := extract(epoch from clock_timestamp());
    v_allowed boolean;
begin
    insert into public.astro_rate_limits (subject, request_count, window_start)
    values (p_subject, 1, v_now)
    on conflict (subject) do update
    set request_count = case
            when v_now - astro_rate_limits.window_start >= p_window_seconds then 1
            else astro_rate_limits.request_count + 1
        end,
        window_start = case
            when v_now - astro_rate_limits.window_start >= p_window_seconds then v_now
            else astro_rate_limits.window_start
        end
    where v_now - astro_rate_limits.window_start >= p_window_seconds
       or astro_rate_limits.request_count < p_limit
    returning true into v_allowed;

    return coalesce(v_allowed, false);
end;
$$;

create or replace function public.astro_claim_nonce(
    p_device_id text,
    p_nonce text,
    p_max_age_seconds integer
) returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_now double precision := extract(epoch from clock_timestamp());
    v_claimed boolean;
begin
    delete from public.astro_device_nonces
    where seen_at < v_now - p_max_age_seconds;

    insert into public.astro_device_nonces (device_id, nonce, seen_at)
    values (p_device_id, p_nonce, v_now)
    on conflict (device_id, nonce) do nothing
    returning true into v_claimed;

    return coalesce(v_claimed, false);
end;
$$;

create or replace function public.astro_register_security_strike(
    p_subject text,
    p_reason text
) returns table (strikes integer, blocked_until double precision)
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_now double precision := extract(epoch from clock_timestamp());
    v_strikes integer;
    v_blocked_until double precision;
begin
    insert into public.astro_security_blocks
        (subject, reason, blocked_until, strikes, updated_at)
    values (p_subject, p_reason, v_now, 1, v_now)
    on conflict (subject) do update
    set strikes = case
            when astro_security_blocks.blocked_until < v_now then 1
            else astro_security_blocks.strikes + 1
        end,
        reason = excluded.reason,
        updated_at = excluded.updated_at
    returning astro_security_blocks.strikes into v_strikes;

    v_blocked_until := v_now + least(3600, 60 * power(2, least(v_strikes - 1, 6)));
    update public.astro_security_blocks b
    set blocked_until = v_blocked_until
    where b.subject = p_subject;
    strikes := v_strikes;
    blocked_until := v_blocked_until;
    return next;
end;
$$;

create or replace function public.astro_append_conversation(
    p_subject text,
    p_session_id text,
    p_role text,
    p_text text
) returns void
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    perform pg_advisory_xact_lock(
        hashtextextended(p_subject || E'\x1f' || p_session_id, 0)
    );
    insert into public.astro_conversation_messages
        (subject, session_id, role, text, created_at)
    values (
        p_subject, p_session_id, p_role, p_text,
        extract(epoch from clock_timestamp())
    );

    delete from public.astro_conversation_messages
    where id in (
        select id
        from public.astro_conversation_messages
        where subject = p_subject and session_id = p_session_id
        order by id desc
        offset 100
    );
end;
$$;

create or replace function public.astro_replace_code_findings(p_findings jsonb)
returns void
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    delete from public.astro_code_findings;
    insert into public.astro_code_findings (severity, file, line, rule, detail, created_at)
    select severity, file, line, rule, detail, extract(epoch from clock_timestamp())
    from jsonb_to_recordset(p_findings) as finding(
        severity text, file text, line integer, rule text, detail text
    );
end;
$$;

create or replace function public.astro_cleanup_expired_state()
returns void
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_now double precision := extract(epoch from clock_timestamp());
begin
    delete from public.astro_device_nonces where seen_at < v_now - 120;
    delete from public.astro_device_credentials where expires_at < v_now;
    delete from public.astro_security_blocks where blocked_until < v_now;
    delete from public.astro_rate_limits where window_start < v_now - 86400;
    delete from public.astro_conversation_messages
    where created_at < v_now - 30 * 24 * 60 * 60;
end;
$$;

revoke all on function public.astro_check_rate_limit(text, integer, integer)
    from public, anon, authenticated;
revoke all on function public.astro_claim_nonce(text, text, integer)
    from public, anon, authenticated;
revoke all on function public.astro_register_security_strike(text, text)
    from public, anon, authenticated;
revoke all on function public.astro_append_conversation(text, text, text, text)
    from public, anon, authenticated;
revoke all on function public.astro_replace_code_findings(jsonb)
    from public, anon, authenticated;
revoke all on function public.astro_cleanup_expired_state()
    from public, anon, authenticated;
grant execute on function public.astro_check_rate_limit(text, integer, integer)
    to service_role;
grant execute on function public.astro_claim_nonce(text, text, integer)
    to service_role;
grant execute on function public.astro_register_security_strike(text, text)
    to service_role;
grant execute on function public.astro_append_conversation(text, text, text, text)
    to service_role;
grant execute on function public.astro_replace_code_findings(jsonb)
    to service_role;
grant execute on function public.astro_cleanup_expired_state()
    to service_role;
