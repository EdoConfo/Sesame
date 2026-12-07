# Scripts

Repository tools. Run them from the repository root.

## task_graph.py

Keeps the "Sesame" project board and the pinned **Task graph** issue up to date. The `task-graph` workflow (`.github/workflows/task-graph.yml`) runs it whenever an issue is opened, edited, assigned, unassigned, closed or reopened, and it can also be started by hand from the Actions tab.

- **Board**: when an issue is opened it is added to the project with Status `Todo`; when it is assigned it moves to `In progress`, and back to `Todo` when its last assignee is removed. Closed issues are moved to Done by the project's own workflow.
- **Graph**: a mermaid flowchart of every task issue is rebuilt from the native "blocked by" relationships, grouped by milestone and coloured by state (done, in progress, ready, blocked), and written into the body of the pinned issue titled `Task graph`, between `<!-- graph:start -->` and `<!-- graph:end -->`. The rest of that body is left unchanged.

Locally it uses your `gh` login (which needs the `project` scope for the board):

```bash
uv run --no-project python scripts/task_graph.py --dry-run                  # print the mermaid text, change nothing
uv run --no-project python scripts/task_graph.py                            # update the graph issue
uv run --no-project python scripts/task_graph.py --dry-run --board-issue 42 # show the Status issue 42 would get
```

### The `PROJECT_TOKEN` secret

The token GitHub gives to workflows cannot change a project owned by a user account, so the board calls use a repository secret named `PROJECT_TOKEN`. Without it the graph is still updated and the board job only prints a warning. To create it:

1. On GitHub, open **Settings → Developer settings → Personal access tokens → Tokens (classic)** of the project owner's account and generate a token with the `project` and `repo` scopes.
2. In the repository, open **Settings → Secrets and variables → Actions → New repository secret**, name it `PROJECT_TOKEN` and paste the token.

Or, from a terminal with the token copied: `gh secret set PROJECT_TOKEN --repo EdoConfo/Sesame`.
