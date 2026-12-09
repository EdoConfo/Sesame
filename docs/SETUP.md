# Setup

How to prepare a computer for working on Sesame, on macOS or Windows (11, or 10 version 1809 or later). Do it once per computer, top to bottom. You need a GitHub account with access to `EdoConfo/Sesame` and to the "Sesame" project board. Python does not need to be installed: uv installs the right version.

Windows commands run in PowerShell. Close and reopen the terminal after each install.

| # | What | macOS | Windows | Check | Expected |
| --- | --- | --- | --- | --- | --- |
| 1 | Homebrew (macOS only, installs Git too) | `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`, then on Apple Silicon `echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile` | — | `brew --version` | `Homebrew 4...` |
| 2 | Git | installed with Homebrew | `winget install --id Git.Git -e` | `git --version` | `git version 2...` |
| 3 | GitHub CLI | `brew install gh` | `winget install --id GitHub.cli -e` | `gh --version` | `gh version 2...` |
| 4 | uv | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` | `uv --version` | `uv 0...` |
| 5 | System libraries for PyTorch | — | `winget install --id Microsoft.VCRedist.2015+.x64 -e` | `winget list --id Microsoft.VCRedist.2015+.x64` | one installed package |
| 6 | GitHub sign-in | `gh auth login`, then `gh auth refresh -s project` | same | `gh auth status` | `Logged in to github.com account <you>`, with `project` and `repo` among the token scopes |
| 7 | Board access | accept the invitation from the GitHub notification | same | `gh project view 5 --owner EdoConfo` | the "Sesame" project |
| 8 | Commit identity | `git config --global user.name "Name Surname"` and `git config --global user.email "your-github-email"` | same | `git config --global user.name` and `git config --global user.email` | your name and the email of your GitHub account (or its `noreply` address) |
| 9 | Long paths in Git | — | `git config --global core.longpaths true` | `git config --global core.longpaths` | `true` |
| 10 | Long paths in Windows | — | as administrator: `New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -Value 1 -PropertyType DWORD -Force`, then restart | `(Get-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem).LongPathsEnabled` | `1` |
| 11 | Repository | `gh repo clone EdoConfo/Sesame` | from a short path such as `C:\dev`: `gh repo clone EdoConfo/Sesame` | `git -C Sesame status --short --branch` | `## main...origin/main` |
| 12 | Node.js LTS (frontend, later) | `brew install node` | `winget install --id OpenJS.NodeJS.LTS -e` | `node --version` | `v22...` or newer |
| 13 | LaTeX (report, later) | `brew install --cask mactex-no-gui` (about 5 GB) | `winget install --id MiKTeX.MiKTeX -e` | `latexmk -v` | `Latexmk, John Collins...` |
| 14 | Perl for `latexmk` (later) | included in macOS | `winget install --id StrawberryPerl.StrawberryPerl -e` | `perl -v` | `This is perl 5...` |
| 15 | MiKTeX missing packages (later) | — | `initexmf --set-config-value "[MPM]AutoInstall=1"` | `initexmf --show-config-value "[MPM]AutoInstall"` | `1` |
| 16 | ffmpeg (decodes the WebM audio that browsers record) | `brew install ffmpeg` | `winget install --id Gyan.FFmpeg` | `ffmpeg -version` | `ffmpeg version ...` |

Notes:

- On Windows, if `winget` is missing, install **App Installer** from the Microsoft Store. The first time, `winget` asks you to accept the package agreements; `--accept-source-agreements --accept-package-agreements` accepts them in advance.
- On Windows, a program just installed is not found until the terminal is reopened. In an open PowerShell, reload the PATH with `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`.
- On macOS, the Homebrew installer asks for your password; on Windows, some installers ask for permission in a separate window.
- On Intel Macs, install uv with the official installer as above: Homebrew would build it from source.
- Long paths matter because some libraries have paths over the 260 characters Windows allows by default.

## Backend environment

From the repository folder, install Python 3.11 and every library of the backend into `system/backend/.venv`:

```bash
cd system/backend
uv sync --all-extras
```

Expected: `Resolved ... packages` and then `Installed ... packages`. The first run takes several minutes, mostly for PyTorch; later runs end at once with `Checked ... packages`. Run it again whenever `pyproject.toml` or `uv.lock` change after a pull.

## The `.env` file

Secrets and machine-specific folders come from environment variables, listed with empty values in `.env.example`. Create your own copy in the repository folder (not in `system/backend/`):

| macOS | Windows |
| --- | --- |
| `cp .env.example .env` | `Copy-Item .env.example .env` |

Check: `git status --short` prints nothing for `.env`, because `.gitignore` excludes it.

Fill in the values:

- `SUPABASE_URL`, `SUPABASE_ANON_KEY` and `SUPABASE_SERVICE_ROLE_KEY`: from the shared Supabase project, under **Project Settings › API**. The service role key is used only by the backend, never by the frontend.
- `SESAME_ENCRYPTION_KEY`: see the next section.
- `SESAME_CONFIG`, `SESAME_MODELS_DIR` and `SESAME_DATA_DIR`: leave them empty to use the defaults; an empty value counts as not set.

Nothing reads `.env` on its own: pass it to the commands that need the secrets with `uv run --env-file ../../.env ...` from `system/backend/`. The tests never need it.

## Encryption key

Embeddings are encrypted with a Fernet key before they leave the computer. Every team computer uses **the same key**, because all of them read the same online database: one person generates it once, and the others copy it into their own `.env`.

From `system/backend/`, after `uv sync --all-extras`:

```bash
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Expected: one line of 44 characters ending with `=`, for example `q3Jd...Xk0=`. Put it after `SESAME_ENCRYPTION_KEY=` in `.env`.

Pass the key to a teammate in person or through a password manager. Losing it makes every stored embedding unreadable, and everyone would have to enroll again.

## Never shared

- `.env` and the encryption key are **never committed** and **never pasted in chat**, issues, pull requests, commit messages or screenshots. Never force them into git with `git add -f`.
- If a key leaks, tell the team at once: the Supabase keys are rotated from the dashboard, and a new encryption key means enrolling everyone again.

## Shared folders for models and data

Model weights and datasets are large and never go in the repository. Each computer keeps them in two folders outside it, shared by every copy of the repository on that computer:

| Folder | Default | Variable to change it |
| --- | --- | --- |
| Models | `~/sesame-models` (Windows: `C:\Users\<you>\sesame-models`) | `SESAME_MODELS_DIR` |
| Data (recordings, datasets) | `~/sesame-data` (Windows: `C:\Users\<you>\sesame-data`) | `SESAME_DATA_DIR` |

They are downloaded **once per computer** with the download scripts in `scripts/` (later), never again for a new working copy. Recordings of real people stay only in the data folder, under the consent form in `docs/`.

## Running the tests

From `system/backend/`:

```bash
uv run pytest
```

Expected: a line such as `136 passed in 3.05s`, with no failures. The default tests run offline with the fake adapters: no models, no network, no `.env`. Without ffmpeg (step 16) the WebM decoding tests are reported as skipped.

## Running the API and Swagger (later)

Available once the FastAPI app exists. From `system/backend/`:

```bash
uv run --env-file ../../.env fastapi dev src/sesame/api/main.py
```

Expected, among the first lines:

```text
Server started at http://127.0.0.1:8000
Documentation at http://127.0.0.1:8000/docs
...
INFO:     Application startup complete.
```

With `profile: fake` (the default in `config/default.yaml`) the API uses the fake adapters, so no model is needed. Open <http://127.0.0.1:8000/docs> in a browser: Swagger UI lists the endpoints, and **Try it out** calls them (ReDoc is at `/redoc`). Stop the server with `Ctrl+C`.

## macOS notes

- **Apple Silicon** (M1 or later): `uv sync --all-extras` also installs `mlx-whisper`, which runs Whisper on the Apple GPU. Select it with `asr.engine: mlx_whisper` in a configuration file named by `SESAME_CONFIG`, or from the admin panel; `faster_whisper` works too.
- **Intel**: PyTorch is limited to 2.2.x, the last release with Intel macOS wheels, and `mlx-whisper` is not available: keep `asr.engine: faster_whisper`.
- `cp`, `~` and `/` paths work as written above.

## Windows notes

- Only `faster_whisper` is available; it runs on the CPU with `asr.compute_type: int8`. `mlx-whisper` is skipped by `uv sync` on Windows.
- PyTorch needs the Visual C++ runtime of step 5 above; without it, importing `torch` fails with a missing DLL.
- Use `Copy-Item` instead of `cp`. In paths, `~` means `C:\Users\<you>`, and both `/` and `\` work in `.env` values.
- Keep the repository in a short path such as `C:\dev\Sesame` (step 11), and enable long paths (steps 9 and 10) before the first `uv sync`: some speech libraries have very long file paths.
