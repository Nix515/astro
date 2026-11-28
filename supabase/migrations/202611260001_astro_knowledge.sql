create table if not exists public.astro_knowledge (
    key text primary key,
    payload jsonb not null,
    updated_at timestamptz not null default now()
);

alter table public.astro_knowledge enable row level security;

-- No client-facing policies: access is through the backend service-role credential only.
create index if not exists astro_knowledge_updated_at_idx
    on public.astro_knowledge (updated_at desc);
