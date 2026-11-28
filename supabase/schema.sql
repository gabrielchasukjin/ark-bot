-- Ark Bot memory schema. Paste into Supabase → SQL Editor → Run.
create table if not exists public.memories (
  id bigint generated always as identity primary key,
  topic text not null,
  fact text not null,
  source text default 'agent',
  created_at timestamptz not null default now()
);
create table if not exists public.messages (
  id bigint generated always as identity primary key,
  session_id text not null,
  role text not null,
  content text not null,
  response_id text,
  created_at timestamptz not null default now()
);
create index if not exists messages_session_idx on public.messages (session_id, id desc);
create table if not exists public.routines (
  id bigint generated always as identity primary key,
  name text not null unique,
  prompt text not null,
  interval_sec integer,  -- optional: seconds between runs; null = not on a schedule
  last_run_at timestamptz,
  last_result text,
  enabled boolean not null default true
);

-- Lock everything down: RLS on with no policies = only the server-side secret key can read/write.
alter table public.memories enable row level security;
alter table public.messages enable row level security;
alter table public.routines enable row level security;
