# Scripts

Repository tools. Run them from the repository root.

## check.py

Runs every check needed before a commit reaches `main` and prints one summary line per check (`PASS`, `FAIL` or `SKIP`). It exits with 0 only when no check failed. Run it from the root of your working folder, with the issue you are working on:

```bash
uv run --project system/backend python scripts/check.py --issue 42
```

- **Scope**: lists every changed file (`git diff --name-only origin/main...HEAD`, staged and unstaged changes, and untracked files that git does not ignore) and fails on each one outside the bullet list under `## Allowed paths` of the issue, read with `gh issue view`. A path covers itself and, as a folder, everything below it; an entry with `*`, `?` or `[` is a glob pattern. Without `--issue` the scope check is skipped.
- **Traces**: fails if any forbidden word appears in a tracked file (`git grep -n -i -F`) or in a commit message since `origin/main`. The words are not in the repository: they are read, one per line, from a local file whose path is in the `SESAME_TRACE_WORDS` environment variable. When the variable is not set the check is skipped with a warning.
- **Backend**, from `system/backend/`: `uv sync --all-extras`, then `ruff format --check`, `ruff check`, `pyright`, `lint-imports` (only once import-linter contracts are configured) and `pytest`, each through `uv run`. If the sync fails, the other backend checks are not run.
- **Frontend**, from `system/frontend/`, only when the changes touch `system/frontend/`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`.
- **LaTeX**, only when the changes touch `report/`, `slides/` or `assets/`: `latexmk -pdf -outdir=build main.tex` in `report/` and `slides/`. A document without `main.tex` is skipped; if `latexmk` is not installed, both builds are skipped with a warning.

A part that does not exist yet is skipped with a note, not failed. The script uses no shell commands, so it works the same on macOS and Windows.

### The `SESAME_TRACE_WORDS` variable

Keep the word list in a text file outside the repository, one word per line, and point the variable to it, for example in your shell profile:

```bash
export SESAME_TRACE_WORDS="$HOME/sesame-trace-words.txt"
```

On Windows (PowerShell): `[Environment]::SetEnvironmentVariable("SESAME_TRACE_WORDS", "$HOME\sesame-trace-words.txt", "User")`, then open a new terminal.

## download_models.py

Downloads every pre-trained model into the shared models folder, outside the repository: the folder named by `SESAME_MODELS_DIR`, or `paths.models_dir` of the configuration (default `~/sesame-models`). Every working copy on the computer uses the same folder, so the models are downloaded once per computer. Run it from the repository root, after `uv sync --all-extras` in `system/backend/`:

```bash
uv run --project system/backend python scripts/download_models.py               # every model
uv run --project system/backend python scripts/download_models.py --only ecapa  # one model
```

| Name (`--only`) | Model | Source | Size |
| --- | --- | --- | --- |
| `ecapa` | SpeechBrain ECAPA-TDNN speaker encoder | Hugging Face `speechbrain/spkrec-ecapa-voxceleb` | about 85 MB |
| `faster-whisper-large-v3` | Whisper large-v3 for faster-whisper | Hugging Face `Systran/faster-whisper-large-v3` | about 3 GB |
| `mlx-whisper-large-v3` | Whisper large-v3 for mlx-whisper, **Apple Silicon only** | Hugging Face `mlx-community/whisper-large-v3-mlx` | about 3 GB |
| `aasist` | AASIST anti-spoofing weights (`AASIST.pth`) | GitHub `clovaai/aasist` | about 1 MB |
| `silero-vad` | Silero VAD (`silero_vad.jit`) | GitHub `snakers4/silero-vad`, release `v6.3` | about 2 MB |

- Each model goes in a folder with its name inside the models folder, e.g. `~/sesame-models/ecapa/`; adapters load it from there.
- Sources are pinned to a commit or release, so every computer gets the same files.
- A model whose folder already exists is skipped. A download first goes into `<name>.partial` and is renamed only when complete: after an error or an interruption, run the script again to resume.
- For each model it prints its size and folder. On Windows and Intel Macs `mlx-whisper-large-v3` is left out, and `--only mlx-whisper-large-v3` exits with an error.
- Nothing is written outside the models folder: the Hugging Face cache is kept in its `.huggingface/` subfolder instead of the home folder.
- Exit code 0 on success, 1 when a download fails, 2 on a wrong option or configuration.

## download_datasets.py

Downloads the public datasets used in the experiments into the shared data folder, outside the repository: the folder named by `SESAME_DATA_DIR`, or `paths.data_dir` of the configuration (default `~/sesame-data`). Every working copy on the computer uses the same folder, so the datasets are downloaded once per computer. Run it from the repository root, after `uv sync --all-extras` in `system/backend/`:

```bash
uv run --project system/backend python scripts/download_datasets.py                   # ASVspoof 2019 LA and RAVDESS
uv run --project system/backend python scripts/download_datasets.py --with-cremad     # also CREMA-D
uv run --project system/backend python scripts/download_datasets.py --with-asvspoof5  # also ASVspoof 5
uv run --project system/backend python scripts/download_datasets.py --only ravdess    # one dataset
```

| Name (`--only`) | Dataset | Source | Downloaded |
| --- | --- | --- | --- |
| `asvspoof2019-la` | ASVspoof 2019, logical access part (`LA.zip`), about 7.6 GB | Edinburgh DataShare, doi:10.7488/ds/2555 | always |
| `asvspoof5` | ASVspoof 5, training, development and evaluation sets with protocols, about 142 GB | Zenodo record 14498691 (v0.1) | with `--with-asvspoof5` |
| `ravdess` | RAVDESS, speech audio only (`Audio_Speech_Actors_01-24.zip`), about 200 MB | Zenodo record 1188976 | always |
| `cremad` | CREMA-D, WAV audio only (`AudioWAV/`, 7442 files) | GitHub `CheyneyComputerScience/CREMA-D`, Git LFS | with `--with-cremad` |

- Each dataset goes in a folder with its name inside `datasets/` of the data folder, e.g. `~/sesame-data/datasets/ravdess/`; experiments read it from there. Archives are extracted there and then deleted.
- Sources are pinned to a record, version or commit, so every computer gets the same files.
- A dataset whose folder already exists is skipped. A dataset is built in `<name>.partial` and renamed only when complete; inside it each file is downloaded into `<file>.part`, and an interrupted download continues from where it stopped: after an error or an interruption, run the script again to resume.
- Files are checked against the MD5 checksums published with them (the DataShare item and both Zenodo records). A file with a wrong checksum is deleted, so the next run downloads it again. CREMA-D publishes none; a damaged archive is still detected when it is extracted.
- For each dataset it prints its license and the reference to cite, also when it is already present. RAVDESS is licensed for non-commercial use only (CC BY-NC-SA 4.0).
- Nothing is written outside the data folder: archive members that would land outside the dataset folder are refused.
- Exit code 0 on success, 1 when a download fails, 2 on a wrong option or configuration.

## export_openapi.py

Writes the OpenAPI schema of the backend to `system/frontend/openapi.json`, the file the frontend API client is generated from. Run it from the repository root, after `uv sync --all-extras` in `system/backend/`, whenever an endpoint or one of its models changes, and commit the new file with that change:

```bash
uv run --project system/backend python scripts/export_openapi.py
```

- The schema comes from the FastAPI app built in memory: no server is started, and no model, configuration file or `.env` is needed.
- The output is deterministic: keys are sorted and line endings are LF on every platform, so running it twice, or on another computer, gives the same file, and a diff in it means the API changed.
- The JSON is laid out as Prettier formats it with `system/frontend/.prettierrc.json` (objects expanded, short arrays on one line within `printWidth`), so the file passes `npm run lint` as written.

## task_graph.py

Keeps the "Sesame" project board, the task graph page and the pinned **Task graph** issue up to date. The `task-graph` workflow (`.github/workflows/task-graph.yml`) runs it whenever an issue is opened, edited, assigned, unassigned, closed or reopened, every 15 minutes (changing a "blocked by" relationship sends no issue event), and by hand from the Actions tab.

- **Board**: when an issue is opened it is added to the project with Status `Todo`; when it is assigned it moves to `In progress`, and back to `Todo` when its last assignee is removed. Closed issues are moved to Done by the project's own workflow.
- **States and steps**: every task is *done* (closed), *in progress* (assigned), *ready* (open, unassigned, every blocker closed) or *blocked*. Its step is 1 + the longest chain of blockers before it, so step 1 tasks can start first. A dependency cycle is reported as a warning and the arrow closing it is ignored.
- **Page**: with `--site <folder>` the script writes a static site: `task-graph/index.html` (a copy of `scripts/task_graph_page.html`), `task-graph/data.json` (every task issue except the graph issue) and an `index.html` that redirects to `task-graph/`, so old links keep working. The workflow publishes it on GitHub Pages, and the page is at <https://edoconfo.github.io/Sesame/task-graph/>. Its title links back to the repository. The page shows the tasks by step, as a mermaid diagram grouped by milestone and as a sortable table, with filters by state, milestone and text; clicking a task opens its details and highlights what blocks it and what it unblocks. Assigned tasks show the GitHub avatar and login of their assignees, also in the diagram. It reads `data.json` again every minute; view, filters and selection are kept in the address, so a link opens the same view.
- **Graph issue**: the body of the pinned issue titled `Task graph` gets, between `<!-- graph:start -->` and `<!-- graph:end -->`, the link to the page and the number of tasks in each state. The rest of that body is left unchanged.
- **Step field**: with `--steps` the board's single-select field `Step` of each task is set to its step. Options are never created: a missing one is reported as a warning, so add it on the board. The workflow passes `--steps` only when `PROJECT_TOKEN` is set.

Locally it uses your `gh` login (which needs the `project` scope for the board):

```bash
uv run --no-project python scripts/task_graph.py --dry-run                  # print the mermaid text, change nothing
uv run --no-project python scripts/task_graph.py --dry-run --site _site     # also write the page into _site
uv run --no-project python scripts/task_graph.py --dry-run --steps          # show the Step values that would change
uv run --no-project python scripts/task_graph.py                            # update the graph issue
uv run --no-project python scripts/task_graph.py --dry-run --board-issue 42 # show the Status issue 42 would get
```

### Previewing the page

The page loads `data.json` with a request, which browsers refuse for files opened from disk, so serve the folder:

```bash
uv run --no-project python scripts/task_graph.py --dry-run --site _site
cd _site
python -m http.server 8000
```

Then open <http://127.0.0.1:8000/task-graph/>. The diagram needs a connection to `cdn.jsdelivr.net`, where the pinned mermaid version is loaded from; the other views work offline. Avatars are loaded from `avatars.githubusercontent.com`; without them only the logins are shown. `_site` is a scratch folder: do not commit it.

### GitHub Pages

In the repository **Settings → Pages**, *Build and deployment* must have **Source: GitHub Actions**. The workflow uploads the site with `actions/upload-pages-artifact` and publishes it with `actions/deploy-pages` in the `github-pages` environment.

### The `PROJECT_TOKEN` secret

The token GitHub gives to workflows cannot change a project owned by a user account, so the board calls use a repository secret named `PROJECT_TOKEN`. Without it the graph is still updated and the board job only prints a warning. To create it:

1. On GitHub, open **Settings → Developer settings → Personal access tokens → Tokens (classic)** of the project owner's account and generate a token with the `project` and `repo` scopes.
2. In the repository, open **Settings → Secrets and variables → Actions → New repository secret**, name it `PROJECT_TOKEN` and paste the token.

Or, from a terminal with the token copied: `gh secret set PROJECT_TOKEN --repo EdoConfo/Sesame`.
