# Running the full system

How to start the complete Sesame system (real models, Supabase, backend and frontend), enroll one person and verify them. Start from a computer prepared as in [SETUP.md](SETUP.md), with the `.env` file filled in; this guide does not repeat those steps.

Steps 1 to 3 are done once per computer, and the migrations check of step 4 after a pull that adds a migration. Every other time, start from [step 5](#5-start-the-backend).

Commands run from the repository folder unless a step says otherwise. On Windows they run in PowerShell. `<you>` stands for your user name.

## 1. Update the libraries

After a pull, install the libraries of both parts. The commands are the same on macOS and Windows:

```bash
cd system/backend
uv sync --all-extras
cd ../frontend
npm ci
cd ../..
```

Expected: `uv` ends with a list of installed packages or with `Checked ... packages`, and `npm` with `added ... packages`. The `npm warn` and `npm notice` lines can be ignored.

## 2. Download models and datasets

Once per computer. Same command on macOS and Windows:

```bash
uv run --project system/backend --env-file .env python scripts/download_models.py
```

Expected, for each model, its size and folder. The first run downloads about 3 GB (6 GB on Apple Silicon); later runs only confirm that everything is there:

```text
Models folder: /Users/<you>/sesame-models
[skip] ecapa: already present
ecapa: 84.9 MB in /Users/<you>/sesame-models/ecapa
[skip] faster-whisper-large-v3: already present
faster-whisper-large-v3: 2.9 GB in /Users/<you>/sesame-models/faster-whisper-large-v3
...
```

The models go in `SESAME_MODELS_DIR` and the datasets in `SESAME_DATA_DIR`; with empty values the folders are `sesame-models` and `sesame-data` in your home folder.

The running system does **not** need the datasets: only the experiments read them. To check the data folder with the smallest one (about 200 MB):

```bash
uv run --project system/backend --env-file .env python scripts/download_datasets.py --only ravdess
```

Expected: the license and the citation of the dataset, then `ravdess: /Users/<you>/sesame-data/datasets/ravdess`. The other datasets, their sizes and options are listed in [scripts/README.md](../scripts/README.md).

## 3. Select the real profile

The default configuration, `system/backend/config/default.yaml`, uses the fake adapters and keeps the profiles in memory. Do not edit it: make your own copy outside the repository.

| macOS | Windows |
| --- | --- |
| `cp system/backend/config/default.yaml ~/sesame-real.yaml` | `Copy-Item system/backend/config/default.yaml ~/sesame-real.yaml` |

Neither command prints anything. Open the copy in an editor and change these two values:

```yaml
storage:
  backend: supabase

profile: real
```

Then point to it in `.env`:

```text
SESAME_CONFIG=~/sesame-real.yaml
```

Check that `.env` has a value for `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` and `SESAME_ENCRYPTION_KEY` too. They are explained in [SETUP.md](SETUP.md#the-env-file).

## 4. Check the Supabase migrations

All team computers share one database, so usually somebody has already applied the migrations. You need the [Supabase CLI](https://supabase.com/docs/guides/cli/getting-started), signed in with `supabase login` to an account that can open the project. `<ref>` is the first part of `SUPABASE_URL`: `https://<ref>.supabase.co`.

From `system/`, on macOS and Windows, list what is missing without changing anything:

```bash
supabase db push --workdir . --project-ref <ref> --dry-run
```

Expected when nothing is missing: `Remote database is up to date.` Otherwise the migrations are listed under `Would push these migrations:`. In that case read them, because a migration can delete data and cannot be undone, tell the team, and apply them:

```bash
supabase db push --workdir . --project-ref <ref>
```

Expected: the CLI asks for confirmation, then prints `Applying migration <file>...` for each file and `Finished supabase db push.` Run the dry run again: it now says that the database is up to date. The rules for migrations, and the same commands with a connection string, are in [system/supabase/README.md](../system/supabase/README.md).

## 5. Start the backend

In a first terminal, from `system/backend/`, on macOS and Windows:

```bash
uv run --env-file ../../.env fastapi dev src/sesame/api/main.py
```

Expected:

```text
Server started at http://127.0.0.1:8000
Documentation at http://127.0.0.1:8000/docs
...
INFO:     Waiting for application startup.
INFO:     Application startup complete.
```

The models are loaded between the last two lines, which takes from 10 seconds to half a minute on an Intel Mac. Wait for `Application startup complete.` before going on, and leave the terminal open.

Open <http://127.0.0.1:8000/health> in the browser to check which profile is in use. Expected:

```json
{"status":"ok","version":"0.1.0","profile":"real"}
```

## 6. Start the frontend

In a second terminal, from `system/frontend/`, on macOS and Windows:

```bash
npm run dev
```

Expected: `VITE v8... ready in ... ms`, then `Local:   http://localhost:5173/`. Leave this terminal open too.

## 7. Open the interface

Open <http://localhost:5173> in the browser. The **Enrollment** screen appears, with **Enrollment**, **Verification** and **Admin panel** at the top. The **Language** menu above them changes the language of the interface; the texts quoted below are the English ones.

To see the scores, open **Admin panel** and set **Demo mode** to **On**: `Settings saved.` appears. Changes made in this panel are lost when the backend stops; to start always with demo mode on, set `demo_mode: true` in `sesame-real.yaml`.

## Walkthrough: one enrollment

Use a quiet room. The first time you record, the browser asks for the microphone: allow it. Every recording works the same way: **Start recording**, speak, **Stop**, **Next**.

1. In **Enrollment**, choose the language you will answer in, write a name and surname and click **Start enrollment**.
2. Say the name and surname three times, one recording each (`Recording 1 of 3`).
3. Answer the ten personal questions aloud, one recording each. Use short answers that you will remember, because they must be the same at every access. `Please wait…` stays on screen while an answer is transcribed: about 10 to 20 seconds on an Intel Mac.
4. At the end the screen says `Enrollment complete. You can now access with your voice.`

The person is now listed in **Admin panel › Enrolled users**.

## Walkthrough: one verification

1. Open **Verification**, choose the language used at enrollment and click **I am alone, start**.
2. Say the name and surname.
3. Answer each question before its countdown ends. Between four and six questions appear, and half of them are **decoys**, which were not asked at enrollment: say anything to those, they do not count.
4. Read the six digits aloud before the 10 seconds run out.
5. Read the outcome in the **Result** step: `Identity verified. Access granted.` or `Access denied: your identity could not be verified.` Nothing before this step says whether a check failed.

A silent alarm looks the same as a normal access on this screen, on purpose.

With demo mode on, **Demo analysis** appears under the outcome and shows, next to their thresholds:

| Row | Meaning |
| --- | --- |
| Questions answered correctly | Right answers out of the real questions; decoys are not counted |
| Voice score | Similarity with the enrolled voice, which must reach `T_voice` |
| Digits check | Whether the digits were repeated correctly |
| Coercion signal | `Yes` when every answer was wrong, which raises the silent alarm if the voice matches |
| Spoof score | High for a replayed or synthetic voice: `Failed` above the spoof threshold, and the access is denied |
| Stress score | `Failed` above the stress threshold, which raises the silent alarm |
| Fused score | Voice, answers and digits together, which must reach `T_final` |

**Who was really speaking?** stores the true label of the attempt for the evaluation: choose one and click **Send label**. `Label saved.` confirms it.

After three failed attempts a name is locked for five minutes.

To remove a test profile, click **Delete** next to it in **Admin panel › Enrolled users** and confirm. Do it after every test, because the database is shared. The attempts stay in the log, which holds no name in clear.

## Stop everything

Press `Ctrl+C` in the frontend terminal and in the backend terminal, on macOS and Windows. The prompt comes back in both. Enrolled profiles stay in Supabase; enrollments and verifications in progress are lost.

## Switch back to the fake adapters

Empty the variable in `.env`, then stop and start the backend again as in step 5:

```text
SESAME_CONFIG=
```

<http://127.0.0.1:8000/health> now answers with `"profile":"fake"`, and the backend starts in a few seconds, with no model and no database. `sesame-real.yaml` can stay where it is for the next time.

The fake adapters read only WAV files, so they are meant for Swagger at <http://127.0.0.1:8000/docs> and not for the recordings of the browser.

## Troubleshooting

When the backend cannot start, the useful line is the last one that begins with an error name, just above `Application startup failed. Exiting.` The backend does not notice changes to `.env` or `sesame-real.yaml`: after a fix, press `Ctrl+C` and start it again.

| Message or symptom | Cause | Fix |
| --- | --- | --- |
| `Whisper weights not found in ...`, or the same for another model | The model is not in `SESAME_MODELS_DIR` | Run the command given in the message, from the repository folder ([step 2](#2-download-models-and-datasets)) |
| `SESAME_ENCRYPTION_KEY is not set` or `SUPABASE_URL is not set` | Empty value in `.env`, or backend started without `--env-file ../../.env` | Fill it in and use the full command of [step 5](#5-start-the-backend) |
| `SESAME_ENCRYPTION_KEY is not a valid Fernet key` | Key cut or mistyped | Copy the whole team key again: 44 characters ending with `=` |
| `Cannot connect to Supabase: check SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.` | Malformed address or key | Copy both again from the project settings |
| The backend starts, but the interface says `The profile storage cannot be reached` | Wrong `SUPABASE_SERVICE_ROLE_KEY`, no network, or Supabase project paused | Check the key and the connection, and that the project is active in the Supabase dashboard |
| `Stored data cannot be decrypted with the current key.` in the admin panel | `SESAME_ENCRYPTION_KEY` is not the one the profiles were saved with | Use the team key |
| `Cannot read the configuration file ...` | Wrong path in `SESAME_CONFIG` | Correct the path |
| `Missing key '...'.` | `sesame-real.yaml` is older than the default configuration | Make the copy again ([step 3](#3-select-the-real-profile)) |
| `/health` says `"profile":"fake"` | `SESAME_CONFIG` is empty, or `profile` was not changed in the copy | Repeat [step 3](#3-select-the-real-profile) |
| Backend: `[Errno 48] Address already in use` (on Windows, `[WinError 10013]` or `[WinError 10048]`) | Another program, often a backend left open, uses port 8000 | Close it, as shown below. Do not change the port: the frontend looks for the backend on 8000 |
| Frontend: `Found another Vite dev process for this project` | The frontend is already running | Use the address in the message, or stop that process |
| `Microphone access was denied.` | The browser blocks the microphone for this page | Allow it in the site settings next to the address bar and reload. On macOS also check **System Settings › Privacy & Security › Microphone**, on Windows **Settings › Privacy & security › Microphone** |
| `No microphone is available in this browser.` | No microphone connected, or page opened from another address | Connect one and open the page as `http://localhost:5173`: browsers allow the microphone only on `localhost` or HTTPS |
| Interface: `Something went wrong on the server. Try again later.` or `The server could not complete the request.` | Usually the backend is not running or is still loading the models | Wait for `Application startup complete.` in the backend terminal |

To find the program that uses port 8000:

| macOS | Windows |
| --- | --- |
| `lsof -nP -iTCP:8000 -sTCP:LISTEN` | `Get-NetTCPConnection -LocalPort 8000 -State Listen` |

Expected: one line per process, with its number under `PID` (macOS) or `OwningProcess` (Windows). Close the terminal it runs in, or stop it with `kill <PID>` on macOS and `Stop-Process -Id <PID>` on Windows.
