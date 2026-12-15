# Supabase migrations

The shared Supabase project holds the profiles of the enrolled users, the log of verification attempts, the lockout state of claimed names and, in a private Storage bucket, the experiment recordings. Its schema and buckets are defined only by the SQL files in `migrations/`, applied in order of their timestamp. Never change the schema from the dashboard: every change is a new migration, so all team computers and the report describe the same database.

## Rules for a migration

- File name `<YYYYMMDDHHMMSS>_<what_it_does>.sql`, e.g. `20261208120000_create_profiles.sql`. A migration already applied is never edited: fix it with a new one.
- Every new table enables **Row Level Security** in the same migration. Only the backend, with the `service_role` key, reads or writes; `anon` and `authenticated` get no grant and no policy.
- No column holds raw audio, a plain answer, a claimed name in clear or a key: names are stored as keyed hashes (HMAC) plus ciphertext, answers as scrypt hashes with a salt, embeddings and the prosodic baseline as ciphertext encrypted on the device.

## Tables

| Table | Content |
| --- | --- |
| `profiles` | One row per enrolled user: keyed hash and ciphertext of the name, language, encrypted name voiceprint and prosodic baseline, embedding model. |
| `profile_answers` | One row per question of a user, at most one answer per question: scrypt hash and salt of the answer, encrypted answer embedding. No duress answer: coercion is signalled by giving every answer wrong. Deleted with its profile. |
| `attempts` | One row per verification: keyed hash of the claimed name, stored also for names that are not enrolled, final outcome (`accept`, `reject` or `alarm`) and, only in demo mode, the ground truth label (`genuine`, `impostor`, `replay` or `clone`, never a name). No transcript, digit challenge or score. |
| `lockouts` | One row per claimed name, enrolled or not: keyed hash of the name, failure count and end of the current lock (empty when the name is not locked). |

## Storage

| Bucket | Content |
| --- | --- |
| `recordings` | The clips recorded with consent for the experiments (`docs/recording_protocol.md`). Private: no public URLs, at most 10 MiB per object, only `audio/flac` and `audio/wav`. |

The running system never stores audio: this bucket is used only by the team's recording and experiment tools. Only the `service_role` key can list, read, upload or delete its objects: a restrictive policy on `storage.objects` denies `anon` and `authenticated` any access to the bucket, whatever permissive policy is added later. Upload tools must set the content type explicitly (`audio/flac` or `audio/wav`): without it the Storage client sends `text/plain`, and other labels such as `audio/x-wav` are refused.

Objects follow `<participant_code>/<session>/<take>.flac`, or `<take>.wav` for a WAV clip, e.g. `P01/s1/name_01.flac` or `P01/s2/digits_01.flac`. The recording protocol asks for FLAC. Participant codes (`P01`, `P02`, ...) and sessions (`s1`, `s2`) are the ones of the recording protocol, and take names follow its naming of the clips. A participant code never contains a name or any other personal data: the link between codes and people exists only in the code-to-participant key, kept offline as the protocol requires.

## Applying the migrations

You need the [Supabase CLI](https://supabase.com/docs/guides/cli/getting-started) (`supabase --version`) and the connection string of the shared project, from the dashboard under **Connect › Session pooler**, with the database password filled in. Treat it like any other secret: never commit it, paste it in chat or put it in an issue.

From `system/` (the folder that contains `supabase/`):

1. Check which migrations would run, without changing anything:
   ```bash
   supabase db push --workdir . --db-url "<connection string>" --dry-run
   ```
2. Apply them:
   ```bash
   supabase db push --workdir . --db-url "<connection string>"
   ```

The CLI records the applied migrations in the database, so running `db push` again applies only the new ones. Apply a migration only after its pull request is merged into `main`, and tell the team, since every computer uses the same database.
