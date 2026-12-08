-- Private Storage bucket for the experiment recordings.
--
-- The running system never stores audio; this bucket only holds the clips
-- recorded with consent for the experiments, so every team computer evaluates
-- the same data. Objects follow <participant_code>/<session>/<take>.<ext>, and
-- participant codes (P01, P02, ...) never contain names.

-- Upsert, so the bucket ends up with these settings even if it was created
-- by hand before this migration ran.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
    'recordings',
    'recordings',
    -- Never public: there are no public URLs for these clips.
    false,
    -- 10 MiB per object. A clip is at most a few tens of seconds of 16 kHz
    -- mono audio, about 1 MiB as WAV, so anything larger is a mistake.
    10485760,
    -- Clients must set the content type on upload: without it the Storage
    -- client sends text/plain, and WAV labelled audio/x-wav is refused too.
    array['audio/flac', 'audio/wav']
)
on conflict (id) do update set
    name = excluded.name,
    public = excluded.public,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

-- Access: only the service role, which bypasses Row Level Security, may
-- reach these objects; the team's recording and experiment tools use it.
-- Row Level Security is always on for storage.objects, so without a policy
-- anon and authenticated can do nothing here. A restrictive policy is ANDed
-- with every permissive one, so this one keeps them out of the bucket even if
-- a later permissive policy on storage.objects forgets to filter by bucket.
create policy "recordings: no client access"
    on storage.objects
    as restrictive
    for all
    to anon, authenticated
    using (bucket_id <> 'recordings')
    with check (bucket_id <> 'recordings');
