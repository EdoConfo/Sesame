-- Profiles of enrolled users and the answers to their personal questions.
--
-- Nothing here is readable without the team keys: the claimed name is kept
-- only as a keyed hash (HMAC-SHA256) for lookup plus a copy encrypted on the
-- device (Fernet) for the admin list; voiceprints and the prosodic baseline
-- are encrypted on the device before upload; answers are normalized and hashed
-- with scrypt and a per-answer salt. No raw audio, plain answer, plain name or
-- key is ever stored.

create table public.profiles (
    id uuid primary key default gen_random_uuid(),
    -- HMAC-SHA256 of the normalized name, from NameKeyer: always 32 bytes.
    name_key bytea not null unique check (octet_length(name_key) = 32),
    -- Normalized name encrypted on the device with NameCipher, read only by
    -- the admin list of users.
    name_ciphertext bytea not null check (octet_length(name_ciphertext) > 0),
    -- Language chosen at enrollment: answers are checked as text, so they
    -- must be given in the same language at every verification.
    language text not null check (language in ('en', 'it')),
    -- Name voiceprint (average of the enrollment embeddings), encrypted.
    name_embedding_ciphertext bytea not null
        check (octet_length(name_embedding_ciphertext) > 0),
    -- Prosodic profile in calm conditions, encrypted, for stress detection.
    prosody_baseline_ciphertext bytea not null
        check (octet_length(prosody_baseline_ciphertext) > 0),
    -- Model that produced the embeddings: embeddings of different models
    -- cannot be compared, so a profile is tied to the model that enrolled it.
    embedding_model text not null check (length(embedding_model) > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

comment on table public.profiles is
    'Enrolled users; no raw audio and no name in clear, only hashes and ciphertext.';

create table public.profile_answers (
    profile_id uuid not null references public.profiles (id) on delete cascade,
    -- Identifier of the question in the question pool, stored in clear so the
    -- system knows what to ask.
    question_id text not null check (length(question_id) > 0),
    -- scrypt hash of the normalized answer, never the answer itself.
    answer_hash bytea not null check (octet_length(answer_hash) > 0),
    salt bytea not null check (octet_length(salt) > 0),
    -- Voice embedding of the enrolled answer, encrypted; null when the answer
    -- was enrolled without a usable voice sample.
    embedding_ciphertext bytea null
        check (embedding_ciphertext is null or octet_length(embedding_ciphertext) > 0),
    -- True for the duress answer, which accepts and raises a silent alarm.
    is_duress boolean not null default false,
    primary key (profile_id, question_id)
);

comment on table public.profile_answers is
    'Answers of each profile, hashed with scrypt and a salt; embeddings encrypted.';

-- Keep updated_at in step with every change, whoever writes the row.
create function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at := now();
    return new;
end;
$$;

create trigger profiles_set_updated_at
    before update on public.profiles
    for each row
    execute function public.set_updated_at();

-- Only the backend, with the service role, may read or write these tables.
-- The service role bypasses Row Level Security; with RLS enabled and no
-- policy, every other role sees no row and can change none. The grants are
-- revoked as well, so a policy added by mistake later still exposes nothing.
alter table public.profiles enable row level security;
alter table public.profile_answers enable row level security;

revoke all on table public.profiles from anon, authenticated;
revoke all on table public.profile_answers from anon, authenticated;
revoke all on function public.set_updated_at() from public, anon, authenticated;

grant select, insert, update, delete on table public.profiles to service_role;
grant select, insert, update, delete on table public.profile_answers to service_role;
