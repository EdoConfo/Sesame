-- Log of verification attempts and the lockout state of claimed names.
--
-- Both tables are keyed by the keyed hash (HMAC-SHA256) of the claimed name,
-- never by the name itself, and the hash is stored also for names that are
-- not enrolled: an attacker probing unknown names is logged and locked out
-- like anyone else, and the tables do not reveal which names are enrolled.
-- No transcript, digit challenge or score of an answer or of the digits is
-- stored: only the final outcome.

create table public.attempts (
    id uuid primary key default gen_random_uuid(),
    -- HMAC-SHA256 of the normalized claimed name, from NameKeyer: always
    -- 32 bytes, as in profiles, so attempts can be joined to a profile.
    name_key bytea not null check (octet_length(name_key) = 32),
    -- Final decision only: intermediate failures are never revealed.
    outcome text not null check (outcome in ('accept', 'reject', 'alarm')),
    -- Ground truth, set only in demo mode to measure FAR, FRR and EER:
    -- 'genuine' when the claimed person was really speaking, otherwise the
    -- kind of attack. Never a name: the claimed name_key is already here.
    true_label text null
        check (true_label in ('genuine', 'impostor', 'replay', 'clone')),
    created_at timestamptz not null default now()
);

comment on table public.attempts is
    'Verification attempts: keyed hash of the claimed name and final outcome, no name in clear.';

-- The lockout looks at the recent attempts of one claimed name.
create index attempts_name_key_created_at_idx
    on public.attempts (name_key, created_at);

create table public.lockouts (
    -- Same keyed hash as in attempts; one row per claimed name, enrolled or
    -- not, so unregistered names are locked like the others.
    name_key bytea primary key check (octet_length(name_key) = 32),
    -- Failed attempts counted by the lockout logic for this name.
    failures integer not null default 0 check (failures >= 0),
    -- End of the current lock; null when the name is not locked.
    locked_until timestamptz null
);

comment on table public.lockouts is
    'Failed attempts and lock state per claimed name, keyed by its keyed hash.';

-- Only the backend, with the service role, may read or write these tables.
-- The service role bypasses Row Level Security; with RLS enabled and no
-- policy, every other role sees no row and can change none. The grants are
-- revoked as well, so a policy added by mistake later still exposes nothing.
alter table public.attempts enable row level security;
alter table public.lockouts enable row level security;

revoke all on table public.attempts from anon, authenticated;
revoke all on table public.lockouts from anon, authenticated;

grant select, insert, update, delete on table public.attempts to service_role;
grant select, insert, update, delete on table public.lockouts to service_role;
