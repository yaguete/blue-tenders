-- Cuenta en tablas tipadas. RLS activada y sin políticas para el cliente:
-- solo la service role (FastAPI) lee y escribe. Las políticas *_own de 0004 se quitan.

create table if not exists organizations (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  pic text,
  entity_type text,
  country text,
  subsectors text[] default '{}',
  basins text[] default '{}',
  size text,
  trl int,
  role text,
  description text,
  cordis_confirmed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists memberships (
  user_id uuid not null references auth.users (id) on delete cascade,
  org_id uuid not null references organizations (id) on delete cascade,
  role text not null default 'owner',
  created_at timestamptz not null default now(),
  primary key (user_id, org_id)
);

create table if not exists user_prefs (
  user_id uuid primary key references auth.users (id) on delete cascade,
  email text not null,
  onboarded_at timestamptz,
  onboarding_skipped boolean not null default false,
  updates_seen_at timestamptz,
  is_internal boolean not null default false,
  is_anonymous boolean not null default false,
  created_at timestamptz not null default now()
);

alter table saved_opportunities
  add column if not exists status text not null default 'watching';
alter table saved_opportunities drop constraint if exists saved_opportunities_status_check;
alter table saved_opportunities
  add constraint saved_opportunities_status_check
  check (status in ('watching', 'preparing', 'submitted', 'won', 'lost', 'dropped'));
alter table saved_opportunities add column if not exists seen_at timestamptz;
alter table saved_opportunities add column if not exists seen_snapshot jsonb;
alter table saved_opportunities add column if not exists title text;
alter table saved_opportunities add column if not exists reminders_sent int[] not null default '{}';
alter table saved_opportunities add column if not exists updated_at timestamptz;

alter table saved_searches add column if not exists kind text not null default 'search';
alter table saved_searches drop constraint if exists saved_searches_kind_check;
alter table saved_searches
  add constraint saved_searches_kind_check check (kind in ('digest', 'search'));
alter table saved_searches add column if not exists name text;
alter table saved_searches add column if not exists confirmed_at timestamptz;
alter table saved_searches add column if not exists empty_digest boolean not null default false;
alter table saved_searches add column if not exists paused boolean not null default false;
alter table saved_searches add column if not exists created_at timestamptz default now();
alter table saved_searches alter column consent_at drop not null;
alter table saved_searches alter column email drop not null;

alter table email_suppressions add column if not exists email text;

create table if not exists opportunity_dismissals (
  user_id uuid not null references auth.users (id) on delete cascade,
  opportunity_id text not null,
  reason text not null check (reason in ('out_of_sector', 'not_eligible', 'too_big', 'already_known')),
  created_at timestamptz not null default now(),
  primary key (user_id, opportunity_id)
);

create table if not exists account_events (
  id text primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  kind text not null,
  opportunity_id text,
  metadata jsonb default '{}',
  created_at timestamptz not null default now()
);
create index if not exists account_events_user_time on account_events (user_id, created_at);
create index if not exists account_events_kind_time on account_events (kind, created_at);

create table if not exists edition_subscriptions (
  user_id uuid not null references auth.users (id) on delete cascade,
  scope text not null check (scope in ('opportunity', 'programme')),
  scope_id text not null,
  created_at timestamptz not null default now(),
  primary key (user_id, scope, scope_id)
);

create table if not exists calendar_tokens (
  user_id uuid primary key references auth.users (id) on delete cascade,
  token text not null unique,
  created_at timestamptz not null default now()
);

create table if not exists email_outbox (
  id text primary key,
  user_id uuid references auth.users (id) on delete cascade,
  kind text not null check (kind in ('digest', 'reminders', 'confirm')),
  subject text not null,
  html text not null,
  text_body text not null,
  status text not null default 'held' check (status in ('held', 'sent', 'failed')),
  created_at timestamptz not null default now(),
  sent_at timestamptz
);

create table if not exists cordis_orgs (
  pic text primary key,
  name text not null,
  name_norm text not null,
  country text,
  activity_type text,
  sme boolean,
  projects_total int not null default 0
);
create index if not exists cordis_orgs_name_norm
  on cordis_orgs using gin (to_tsvector('simple', name_norm));

alter table opportunities add column if not exists superseded_by text;
create index if not exists field_history_opp_time on field_history (opportunity_id, changed_at);
create index if not exists opportunities_created_at on opportunities (created_at);

drop policy if exists profiles_own on org_profiles;
drop policy if exists saved_own on saved_opportunities;
drop policy if exists alerts_own on saved_searches;

alter table organizations enable row level security;
alter table memberships enable row level security;
alter table user_prefs enable row level security;
alter table opportunity_dismissals enable row level security;
alter table account_events enable row level security;
alter table edition_subscriptions enable row level security;
alter table calendar_tokens enable row level security;
alter table cordis_orgs enable row level security;
alter table email_outbox enable row level security;
alter table email_suppressions enable row level security;

revoke all on organizations, memberships, user_prefs, saved_opportunities, saved_searches,
  opportunity_dismissals, account_events, edition_subscriptions, calendar_tokens,
  email_suppressions, cordis_orgs, email_outbox, org_profiles, subscriptions
  from anon, authenticated;
