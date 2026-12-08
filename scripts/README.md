# Scripts

Repository tools. Run them from the repository root.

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
