# pyright: strict
"""Keep the project board, the task graph page and the pinned graph issue up to date.

The script is driven by the GitHub API through the `gh` command:

* with ``--board-issue N`` it adds issue N to the project board if it is missing
  and sets its Status to ``Todo`` or ``In progress`` from its assignees;
* it reads every task issue with its native "blocked by" relationships, works
  out the state and the step of each task, and writes into the pinned
  ``Task graph`` issue, between the ``<!-- graph:start -->`` and
  ``<!-- graph:end -->`` markers, a link to the task graph page and the number
  of tasks in each state;
* with ``--site DIR`` it also writes the static task graph page: ``index.html``
  (a copy of ``task_graph_page.html``) and ``data.json``, which the page reads;
* with ``--steps`` it sets the board's ``Step`` field of each task to its step.

Project calls use the token in the ``PROJECT_TOKEN`` environment variable when it
is set, because the default workflow token cannot reach a user-owned project; the
other calls use the normal ``gh`` authentication.

Usage, from the repository root:
    uv run --no-project python scripts/task_graph.py --dry-run
    uv run --no-project python scripts/task_graph.py --dry-run --site _site
    uv run --no-project python scripts/task_graph.py
    uv run --no-project python scripts/task_graph.py --board-issue 42
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, cast

logger = logging.getLogger("task_graph")

DEFAULT_REPO = "EdoConfo/Sesame"
DEFAULT_PROJECT_OWNER = "EdoConfo"
DEFAULT_PROJECT_NUMBER = 5
GRAPH_ISSUE_TITLE = "Task graph"
GRAPH_START = "<!-- graph:start -->"
GRAPH_END = "<!-- graph:end -->"
STATUS_FIELD = "Status"
STATUS_TODO = "Todo"
STATUS_IN_PROGRESS = "In progress"
STEP_FIELD = "Step"
PROJECT_TOKEN_ENV = "PROJECT_TOKEN"
NO_MILESTONE = "No milestone"
BLOCK_LABELS = ("voice", "content", "security", "common")
CRITICAL_LABEL = "critical"
BUG_LABEL = "bug"
# Team tasks end with this sentence, in italics: people do them, not code.
TEAM_PATTERN = re.compile(r"Done by the team, not a code task[\s._*]*$")
PAGE_TEMPLATE = Path(__file__).with_name("task_graph_page.html")
SITE_PAGE = "index.html"
SITE_DATA = "data.json"
# The page lives in its own folder of the Pages site, so its address says what it is.
SITE_FOLDER = "task-graph"
# The root of the site sends old links to the page, keeping view and filters after "#".
REDIRECT_PAGE = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Sesame · Task graph</title>
<script>location.replace("{SITE_FOLDER}/" + location.hash);</script>
<meta http-equiv="refresh" content="0; url={SITE_FOLDER}/">
</head>
<body><p>The task graph is at <a href="{SITE_FOLDER}/">{SITE_FOLDER}/</a>.</p></body>
</html>
"""
# GraphQL connections return at most 100 nodes per page.
PAGE_SIZE = 100
# A task with more blockers, labels or assignees than these would be far too
# big for one session.
MAX_BLOCKERS = 50
MAX_LABELS = 20
MAX_ASSIGNEES = 10
MAX_PROJECT_ITEMS = 20

ISSUES_QUERY = """
query($owner: String!, $name: String!, $cursor: String, $pageSize: Int!,
      $maxBlockers: Int!, $maxLabels: Int!, $maxAssignees: Int!) {
  repository(owner: $owner, name: $name) {
    pinnedIssues(first: 3) { nodes { issue { number title } } }
    issues(first: $pageSize, after: $cursor, states: [OPEN, CLOSED]) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        state
        body
        milestone { title }
        labels(first: $maxLabels) { nodes { name } }
        assignees(first: $maxAssignees) { nodes { login } }
        blockedBy(first: $maxBlockers) {
          nodes { number state repository { nameWithOwner } }
        }
      }
    }
  }
}
"""

PROJECT_QUERY = """
query($owner: String!, $number: Int!, $field: String!) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner {
      projectV2(number: $number) {
        id
        field(name: $field) {
          ... on ProjectV2SingleSelectField { id options { id name } }
        }
      }
    }
  }
}
"""

PROJECT_ITEMS_QUERY = """
query($owner: String!, $number: Int!, $field: String!, $cursor: String, $pageSize: Int!) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner {
      projectV2(number: $number) {
        id
        field(name: $field) {
          ... on ProjectV2SingleSelectField { id options { id name } }
        }
        items(first: $pageSize, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            id
            content { ... on Issue { number repository { nameWithOwner } } }
            fieldValueByName(name: $field) {
              ... on ProjectV2ItemFieldSingleSelectValue { name }
            }
          }
        }
      }
    }
  }
}
"""

ISSUE_ITEMS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $maxItems: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      id
      title
      state
      assignees(first: 1) { totalCount }
      projectItems(first: $maxItems, includeArchived: true) { nodes { id project { id } } }
    }
  }
}
"""

ADD_ITEM_MUTATION = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}
"""

SET_OPTION_MUTATION = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $project, itemId: $item, fieldId: $field,
    value: {singleSelectOptionId: $option}
  }) { projectV2Item { id } }
}
"""


class TaskGraphError(Exception):
    """Raised when the GitHub data needed by the script is missing or a call fails."""


class TaskState(Enum):
    """Board state of a task, used to colour its node in the graph."""

    DONE = "done"
    IN_PROGRESS = "progress"
    READY = "ready"
    BLOCKED = "blocked"


# Order of the class lines in the chart and colours matching the issue legend:
# blue = done, yellow = in progress, green = ready, grey = blocked.
STATE_STYLES: dict[TaskState, str] = {
    TaskState.DONE: "fill:#dbeafe,stroke:#2563eb,color:#1e3a8a",
    TaskState.IN_PROGRESS: "fill:#fef9c3,stroke:#ca8a04,color:#713f12",
    TaskState.READY: "fill:#dcfce7,stroke:#16a34a,color:#14532d",
    TaskState.BLOCKED: "fill:#f1f5f9,stroke:#94a3b8,color:#334155",
}

STATE_NAMES: dict[TaskState, str] = {
    TaskState.DONE: "Done",
    TaskState.IN_PROGRESS: "In progress",
    TaskState.READY: "Ready",
    TaskState.BLOCKED: "Blocked",
}


@dataclass(frozen=True)
class Task:
    """One task issue with what the graph needs to know about it.

    Attributes:
        number: Issue number.
        title: Issue title.
        is_open: Whether the issue is open.
        assignees: Logins of the assignees.
        milestone: Milestone title, or None when the issue has no milestone.
        blockers: Numbers of the issues of the same repository blocking this one.
        open_blockers: How many blocking issues, from any repository, are still open.
        labels: Names of the labels.
        body: Issue body in Markdown.
    """

    number: int
    title: str
    is_open: bool
    assignees: tuple[str, ...]
    milestone: str | None
    blockers: tuple[int, ...]
    open_blockers: int
    labels: tuple[str, ...] = ()
    body: str = ""

    @property
    def is_assigned(self) -> bool:
        """Return whether the task has at least one assignee."""
        return bool(self.assignees)

    @property
    def state(self) -> TaskState:
        """Return the board state of the task."""
        if not self.is_open:
            return TaskState.DONE
        if self.is_assigned:
            return TaskState.IN_PROGRESS
        if self.open_blockers == 0:
            return TaskState.READY
        return TaskState.BLOCKED

    @property
    def block(self) -> str | None:
        """Return the block label of the task, or None when it has none."""
        return next((label for label in self.labels if label in BLOCK_LABELS), None)

    @property
    def is_team_task(self) -> bool:
        """Return whether the task is done by the team rather than in code."""
        return TEAM_PATTERN.search(self.body.rstrip()) is not None


def run_gh(
    args: list[str], payload: dict[str, Any] | None = None, token: str | None = None
) -> object:
    """Run a `gh api` call and return its decoded JSON output.

    Args:
        args: Arguments after `gh api`, e.g. ``["graphql"]``.
        payload: Request body, sent as JSON on standard input to avoid command
            line length limits on Windows.
        token: Token to use instead of the normal `gh` authentication.

    Returns:
        The decoded JSON response, or None when the response is empty.

    Raises:
        TaskGraphError: If `gh` is missing or the call fails.
    """
    command = ["gh", "api", *args]
    if payload is not None:
        command += ["--input", "-"]
    env = dict(os.environ)
    if token:
        env["GH_TOKEN"] = token
    try:
        result = subprocess.run(
            command,
            input=json.dumps(payload) if payload is not None else None,
            capture_output=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
    except FileNotFoundError as error:
        raise TaskGraphError("the GitHub CLI `gh` is not installed") from error
    if result.returncode != 0:
        raise TaskGraphError(f"gh api {' '.join(args)} failed: {result.stderr.strip()}")
    if not result.stdout.strip():
        return None
    return json.loads(result.stdout)


def graphql(query: str, variables: dict[str, Any], token: str | None = None) -> dict[str, Any]:
    """Run a GraphQL query and return its ``data`` object.

    Args:
        query: GraphQL query or mutation.
        variables: Values of the query variables.
        token: Token to use instead of the normal `gh` authentication.

    Returns:
        The ``data`` object of the response.

    Raises:
        TaskGraphError: If the call fails or the response reports errors.
    """
    response = run_gh(["graphql"], {"query": query, "variables": variables}, token)
    if not isinstance(response, dict):
        raise TaskGraphError("empty GraphQL response")
    response = cast(dict[str, Any], response)
    if response.get("errors"):
        raise TaskGraphError(f"GraphQL errors: {response['errors']}")
    data = response.get("data")
    if not isinstance(data, dict):
        raise TaskGraphError("GraphQL response without data")
    return cast(dict[str, Any], data)


def split_repo(repo: str) -> tuple[str, str]:
    """Split an ``owner/name`` repository string.

    Args:
        repo: Repository as ``owner/name``.

    Returns:
        The owner and the name.

    Raises:
        TaskGraphError: If the string is not of the form ``owner/name``.
    """
    owner, _, name = repo.partition("/")
    if not owner or not name or "/" in name:
        raise TaskGraphError(f"invalid repository {repo!r}, expected owner/name")
    return owner, name


def page_url(repo: str) -> str:
    """Return the address of the task graph page on GitHub Pages.

    Args:
        repo: Repository as ``owner/name``.

    Returns:
        The address of the page, ending with a slash.
    """
    owner, name = split_repo(repo)
    return f"https://{owner.lower()}.github.io/{name}/{SITE_FOLDER}/"


def parse_task(node: dict[str, Any], repo: str) -> Task:
    """Build a task from one issue node of the issues query.

    Args:
        node: Issue node as returned by `ISSUES_QUERY`.
        repo: Repository as ``owner/name``, to keep only blockers drawn in the graph.

    Returns:
        The task.
    """
    blocker_nodes: list[dict[str, Any]] = node["blockedBy"]["nodes"]
    milestone: dict[str, Any] | None = node["milestone"]
    label_nodes: list[dict[str, Any]] = node["labels"]["nodes"]
    assignee_nodes: list[dict[str, Any]] = node["assignees"]["nodes"]
    return Task(
        number=int(node["number"]),
        title=str(node["title"]),
        is_open=node["state"] == "OPEN",
        assignees=tuple(sorted(str(assignee["login"]) for assignee in assignee_nodes)),
        milestone=str(milestone["title"]) if milestone else None,
        blockers=tuple(
            sorted(
                int(blocker["number"])
                for blocker in blocker_nodes
                if blocker["repository"]["nameWithOwner"].lower() == repo.lower()
            )
        ),
        open_blockers=sum(1 for blocker in blocker_nodes if blocker["state"] == "OPEN"),
        labels=tuple(sorted(str(label["name"]) for label in label_nodes)),
        body=str(node.get("body") or "").replace("\r\n", "\n"),
    )


def fetch_tasks(repo: str) -> tuple[list[Task], int]:
    """Read every task issue of the repository and find the graph issue.

    Args:
        repo: Repository as ``owner/name``.

    Returns:
        The task issues, without the graph issue, and the number of the graph issue.

    Raises:
        TaskGraphError: If no pinned issue is titled `GRAPH_ISSUE_TITLE`.
    """
    owner, name = split_repo(repo)
    nodes: list[dict[str, Any]] = []
    graph_issue: int | None = None
    cursor: str | None = None
    while True:
        variables: dict[str, Any] = {
            "owner": owner,
            "name": name,
            "cursor": cursor,
            "pageSize": PAGE_SIZE,
            "maxBlockers": MAX_BLOCKERS,
            "maxLabels": MAX_LABELS,
            "maxAssignees": MAX_ASSIGNEES,
        }
        data = graphql(ISSUES_QUERY, variables)
        repository: dict[str, Any] = data["repository"]
        for pinned in repository["pinnedIssues"]["nodes"]:
            if pinned["issue"]["title"] == GRAPH_ISSUE_TITLE:
                graph_issue = int(pinned["issue"]["number"])
        page: dict[str, Any] = repository["issues"]
        nodes.extend(page["nodes"])
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    if graph_issue is None:
        raise TaskGraphError(f"no pinned issue titled {GRAPH_ISSUE_TITLE!r} in {repo}")
    return select_tasks(nodes, repo, graph_issue), graph_issue


def select_tasks(nodes: Iterable[dict[str, Any]], repo: str, graph_issue: int) -> list[Task]:
    """Build the task list from issue nodes, leaving out the graph issue.

    Blockers that are not tasks themselves (the graph issue, a deleted issue)
    are dropped from `Task.blockers` so the graph never points to a missing node.

    Args:
        nodes: Issue nodes as returned by `ISSUES_QUERY`.
        repo: Repository as ``owner/name``.
        graph_issue: Number of the pinned graph issue.

    Returns:
        The tasks, sorted by number.
    """
    tasks = [parse_task(node, repo) for node in nodes if int(node["number"]) != graph_issue]
    numbers = {task.number for task in tasks}
    tasks = [
        Task(
            number=task.number,
            title=task.title,
            is_open=task.is_open,
            assignees=task.assignees,
            milestone=task.milestone,
            blockers=tuple(blocker for blocker in task.blockers if blocker in numbers),
            open_blockers=task.open_blockers,
            labels=task.labels,
            body=task.body,
        )
        for task in tasks
    ]
    return sorted(tasks, key=lambda task: task.number)


def compute_steps(tasks: Iterable[Task]) -> tuple[dict[int, int], list[str]]:
    """Give every task its step: 1 + the longest chain of blockers before it.

    Tasks at step 1 have no blockers and can start first. A dependency cycle
    cannot be ordered: the arrow closing it is ignored and reported, so one
    wrong relationship on GitHub never stops the graph from being built.

    Args:
        tasks: Task issues.

    Returns:
        The step of each task number, and one warning per dependency cycle.
    """
    blockers = {task.number: task.blockers for task in tasks}
    steps: dict[int, int] = {}
    warnings: list[str] = []
    visiting: list[int] = []

    def visit(number: int) -> int:
        if number in steps:
            return steps[number]
        visiting.append(number)
        step = 1
        for blocker in blockers[number]:
            if blocker not in blockers:
                continue
            if blocker in visiting:
                cycle = [*visiting[visiting.index(blocker) :], blocker]
                warnings.append(
                    "dependency cycle: " + " -> ".join(f"#{n}" for n in reversed(cycle))
                )
                continue
            step = max(step, visit(blocker) + 1)
        visiting.pop()
        steps[number] = step
        return step

    for number in sorted(blockers):
        visit(number)
    return steps, warnings


def node_id(number: int) -> str:
    """Return the mermaid node identifier of an issue."""
    return f"T{number}"


def node_label(task: Task) -> str:
    """Return the quoted mermaid label of a task, safe for any issue title."""
    title = task.title.replace('"', "#quot;")
    return f'"#{task.number} {title}"'


def milestone_order(milestone: str | None) -> tuple[bool, str]:
    """Sort key putting milestones by title and issues without one last."""
    return (milestone is None, milestone or "")


def render_mermaid(tasks: Iterable[Task]) -> str:
    """Render the task graph as a mermaid flowchart.

    Tasks are grouped in one subgraph per milestone; an arrow goes from a task
    to every task it unblocks; nodes are coloured by `TaskState`.

    Args:
        tasks: Task issues to draw.

    Returns:
        The mermaid text, without code fences, ending with a newline.
    """
    tasks = sorted(tasks, key=lambda task: task.number)
    numbers = {task.number for task in tasks}
    milestones = sorted({task.milestone for task in tasks}, key=milestone_order)
    lines = ["flowchart LR"]
    for index, milestone in enumerate(milestones):
        title = (milestone or NO_MILESTONE).replace('"', "#quot;")
        lines.append(f'  subgraph G{index}["{title}"]')
        lines.extend(
            f"    {node_id(task.number)}[{node_label(task)}]"
            for task in tasks
            if task.milestone == milestone
        )
        lines.append("  end")
    lines.extend(
        f"  {node_id(blocker)} --> {node_id(task.number)}"
        for task in tasks
        for blocker in task.blockers
        if blocker in numbers
    )
    lines.extend(f"  classDef {state.value} {style}" for state, style in STATE_STYLES.items())
    for state in STATE_STYLES:
        members = [node_id(task.number) for task in tasks if task.state is state]
        if members:
            lines.append(f"  class {','.join(members)} {state.value}")
    return "\n".join(lines) + "\n"


def count_states(tasks: Iterable[Task]) -> dict[TaskState, int]:
    """Count the tasks in each state.

    Args:
        tasks: Task issues.

    Returns:
        The number of tasks of each state, every state included.
    """
    counts = dict.fromkeys(TaskState, 0)
    for task in tasks:
        counts[task.state] += 1
    return counts


def render_summary(tasks: Iterable[Task], url: str) -> str:
    """Render the text written into the graph issue: page link and counters.

    The text holds no time stamp, so the issue is edited only when a counter
    changes and not on every scheduled run.

    Args:
        tasks: Task issues.
        url: Address of the task graph page.

    Returns:
        Markdown text ending with a newline.
    """
    counts = count_states(tasks)
    total = sum(counts.values())
    header = " | ".join([*(STATE_NAMES[state] for state in TaskState), "Total"])
    values = " | ".join([*(str(counts[state]) for state in TaskState), str(total)])
    return (
        f"**[Open the interactive task graph]({url})**\n\n"
        f"| {header} |\n"
        f"|{'---:|' * (len(TaskState) + 1)}\n"
        f"| {values} |\n"
    )


def replace_graph(body: str, content: str) -> str:
    """Replace the text between the graph markers, keeping the rest of the body.

    Args:
        body: Current body of the graph issue.
        content: Markdown to put between the markers, ending with a newline.

    Returns:
        The new body.

    Raises:
        TaskGraphError: If the markers are missing or out of order.
    """
    pattern = re.compile(re.escape(GRAPH_START) + r".*?" + re.escape(GRAPH_END), re.DOTALL)
    if not pattern.search(body):
        raise TaskGraphError(f"the graph issue body has no {GRAPH_START} ... {GRAPH_END} block")
    block = f"{GRAPH_START}\n{content}{GRAPH_END}"
    return pattern.sub(lambda _: block, body, count=1)


def update_graph_issue(repo: str, issue: int, content: str) -> bool:
    """Write the summary into the graph issue if it changed.

    Args:
        repo: Repository as ``owner/name``.
        issue: Number of the graph issue.
        content: Markdown from `render_summary`.

    Returns:
        True if the body was updated, False if it was already up to date.

    Raises:
        TaskGraphError: If the issue cannot be read or has no graph markers.
    """
    current = run_gh([f"repos/{repo}/issues/{issue}"])
    if not isinstance(current, dict):
        raise TaskGraphError(f"cannot read issue #{issue}")
    issue_data = cast(dict[str, Any], current)
    body = str(issue_data.get("body") or "")
    # GitHub may store the body with Windows line endings when edited in the browser.
    new_body = replace_graph(body.replace("\r\n", "\n"), content)
    if new_body == body.replace("\r\n", "\n"):
        return False
    run_gh(["-X", "PATCH", f"repos/{repo}/issues/{issue}"], {"body": new_body})
    return True


def site_data(
    tasks: Iterable[Task],
    repo: str,
    graph_issue: int,
    generated: datetime.datetime,
) -> dict[str, Any]:
    """Build the content of ``data.json``, read by the task graph page.

    Args:
        tasks: Task issues, without the graph issue.
        repo: Repository as ``owner/name``.
        graph_issue: Number of the pinned graph issue.
        generated: When the data was read from GitHub, timezone-aware.

    Returns:
        A JSON-serialisable dictionary.
    """
    tasks = sorted(tasks, key=lambda task: task.number)
    steps, warnings = compute_steps(tasks)
    milestones = sorted({task.milestone for task in tasks}, key=milestone_order)
    return {
        "repo": repo,
        "generated": generated.astimezone(datetime.UTC).isoformat(timespec="seconds"),
        "graphIssue": graph_issue,
        "milestones": [milestone or NO_MILESTONE for milestone in milestones],
        "warnings": warnings,
        "tasks": [
            {
                "number": task.number,
                "title": task.title,
                "milestone": task.milestone or NO_MILESTONE,
                "block": task.block,
                "critical": CRITICAL_LABEL in task.labels,
                "bug": BUG_LABEL in task.labels,
                "team": task.is_team_task,
                "state": task.state.value,
                "assignees": list(task.assignees),
                "blockers": list(task.blockers),
                "step": steps[task.number],
                "labels": list(task.labels),
                "body": task.body,
            }
            for task in tasks
        ],
    }


def write_site(folder: Path, data: dict[str, Any]) -> None:
    """Write the static task graph site: the page, its data and a redirect.

    The page and ``data.json`` go into ``folder/task-graph/``; ``folder/index.html``
    redirects there, so links to the root of the site keep working.

    Args:
        folder: Output folder, created if missing.
        data: Content of ``data.json`` from `site_data`.

    Raises:
        TaskGraphError: If the page template is missing.
    """
    if not PAGE_TEMPLATE.is_file():
        raise TaskGraphError(f"page template {PAGE_TEMPLATE.name} not found")
    page_folder = folder / SITE_FOLDER
    page_folder.mkdir(parents=True, exist_ok=True)
    (folder / SITE_PAGE).write_text(REDIRECT_PAGE, encoding="utf-8")
    (page_folder / SITE_PAGE).write_text(
        PAGE_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (page_folder / SITE_DATA).write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def find_option(options: list[dict[str, Any]], wanted: str, field: str = STATUS_FIELD) -> str:
    """Return the identifier of a single-select option, ignoring case.

    Args:
        options: Options of the field.
        wanted: Option name, e.g. ``In progress``.
        field: Field name, for the error message.

    Returns:
        The option identifier.

    Raises:
        TaskGraphError: If no option has that name.
    """
    for option in options:
        if str(option["name"]).casefold() == wanted.casefold():
            return str(option["id"])
    names = ", ".join(str(option["name"]) for option in options)
    raise TaskGraphError(f"the {field} field has no option {wanted!r} (found: {names})")


def sync_board(repo: str, owner: str, project: int, issue: int, dry_run: bool) -> None:
    """Add an issue to the project board and set its Status from its assignees.

    Open issues with an assignee go to ``In progress``, the others to ``Todo``.
    Closed issues are left alone: the project's own workflow moves them to Done.

    Args:
        repo: Repository as ``owner/name``.
        owner: Login of the project owner.
        project: Project number.
        issue: Issue number.
        dry_run: If True, only report what would change.

    Raises:
        TaskGraphError: If the project or its Status field cannot be found.
    """
    token = os.environ.get(PROJECT_TOKEN_ENV) or None
    repo_owner, name = split_repo(repo)
    variables = {"owner": repo_owner, "name": name, "number": issue, "maxItems": MAX_PROJECT_ITEMS}
    data = graphql(ISSUE_ITEMS_QUERY, variables, token)
    content: dict[str, Any] = data["repository"]["issue"]
    if content["title"] == GRAPH_ISSUE_TITLE:
        logger.info("issue #%d is the graph issue, board left unchanged", issue)
        return
    if content["state"] != "OPEN":
        logger.info("issue #%d is closed, board left unchanged", issue)
        return
    status = STATUS_IN_PROGRESS if content["assignees"]["totalCount"] > 0 else STATUS_TODO
    board = graphql(
        PROJECT_QUERY, {"owner": owner, "number": project, "field": STATUS_FIELD}, token
    )
    board_owner: dict[str, Any] = board.get("repositoryOwner") or {}
    board_project: dict[str, Any] | None = board_owner.get("projectV2")
    if not board_project or not board_project.get("field"):
        raise TaskGraphError(f"project {owner}/{project} or its {STATUS_FIELD} field not found")
    options: list[dict[str, Any]] = board_project["field"]["options"]
    option = find_option(options, status)
    item = next(
        (
            node["id"]
            for node in content["projectItems"]["nodes"]
            if node["project"]["id"] == board_project["id"]
        ),
        None,
    )
    if dry_run:
        action = "set" if item else "add and set"
        logger.info("dry run: would %s issue #%d to %s", action, issue, status)
        return
    if item is None:
        added = graphql(
            ADD_ITEM_MUTATION, {"project": board_project["id"], "content": content["id"]}, token
        )
        item = added["addProjectV2ItemById"]["item"]["id"]
        logger.info("added issue #%d to the project", issue)
    graphql(
        SET_OPTION_MUTATION,
        {
            "project": board_project["id"],
            "item": item,
            "field": board_project["field"]["id"],
            "option": option,
        },
        token,
    )
    logger.info("issue #%d set to %s", issue, status)


@dataclass(frozen=True)
class StepChange:
    """A board item whose Step field must be set.

    Attributes:
        item: Project item identifier.
        number: Issue number.
        option: Identifier of the wanted option.
        step: Wanted step, for the log.
    """

    item: str
    number: int
    option: str
    step: int


def plan_step_changes(
    items: Iterable[dict[str, Any]],
    options: list[dict[str, Any]],
    steps: dict[int, int],
    repo: str,
) -> tuple[list[StepChange], list[str]]:
    """Work out which board items need a new Step value.

    Options are never created: a step without a matching option is reported,
    so the team decides how many steps the board shows.

    Args:
        items: Project item nodes as returned by `PROJECT_ITEMS_QUERY`.
        options: Options of the Step field.
        steps: Wanted step of each task number.
        repo: Repository as ``owner/name``, to skip items of other repositories.

    Returns:
        The changes to make and one warning per step without an option.
    """
    option_ids = {str(option["name"]): str(option["id"]) for option in options}
    changes: list[StepChange] = []
    warnings: list[str] = []
    for item in items:
        content: dict[str, Any] = item.get("content") or {}
        if "number" not in content:
            continue
        if str(content["repository"]["nameWithOwner"]).lower() != repo.lower():
            continue
        number = int(content["number"])
        if number not in steps:
            continue
        wanted = str(steps[number])
        current: dict[str, Any] = item.get("fieldValueByName") or {}
        if current.get("name") == wanted:
            continue
        if wanted not in option_ids:
            warnings.append(f"issue #{number}: the {STEP_FIELD} field has no option {wanted!r}")
            continue
        changes.append(StepChange(str(item["id"]), number, option_ids[wanted], steps[number]))
    return changes, warnings


def sync_steps(repo: str, owner: str, project: int, steps: dict[int, int], dry_run: bool) -> None:
    """Set the board's Step field of every task to its step.

    Args:
        repo: Repository as ``owner/name``.
        owner: Login of the project owner.
        project: Project number.
        steps: Step of each task number.
        dry_run: If True, only report what would change.

    Raises:
        TaskGraphError: If the project cannot be read or a call fails.
    """
    token = os.environ.get(PROJECT_TOKEN_ENV) or None
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        variables: dict[str, Any] = {
            "owner": owner,
            "number": project,
            "field": STEP_FIELD,
            "cursor": cursor,
            "pageSize": PAGE_SIZE,
        }
        data = graphql(PROJECT_ITEMS_QUERY, variables, token)
        board_owner: dict[str, Any] = data.get("repositoryOwner") or {}
        board_project: dict[str, Any] | None = board_owner.get("projectV2")
        if not board_project:
            raise TaskGraphError(f"project {owner}/{project} not found")
        page: dict[str, Any] = board_project["items"]
        items.extend(page["nodes"])
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    field: dict[str, Any] | None = board_project.get("field")
    if not field:
        logger.warning("warning: the board has no %s field, steps not set", STEP_FIELD)
        return
    changes, warnings = plan_step_changes(items, field["options"], steps, repo)
    for warning in warnings:
        logger.warning("warning: %s", warning)
    for change in changes:
        if dry_run:
            logger.info("dry run: would set issue #%d to step %d", change.number, change.step)
            continue
        graphql(
            SET_OPTION_MUTATION,
            {
                "project": board_project["id"],
                "item": change.item,
                "field": field["id"],
                "option": change.option,
            },
            token,
        )
    if not dry_run:
        logger.info("board: %d step value(s) updated", len(changes))


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command line arguments."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the mermaid text and change nothing on GitHub",
    )
    parser.add_argument(
        "--board-issue",
        type=int,
        metavar="N",
        help="first add issue N to the project board and set its Status",
    )
    parser.add_argument(
        "--site",
        type=Path,
        metavar="DIR",
        help="also write the task graph site into DIR (the page is in DIR/task-graph/)",
    )
    parser.add_argument(
        "--steps",
        action="store_true",
        help=f"also set the board's {STEP_FIELD} field of every task to its step",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository as owner/name (default: %(default)s)",
    )
    parser.add_argument("--project-owner", default=DEFAULT_PROJECT_OWNER)
    parser.add_argument("--project-number", type=int, default=DEFAULT_PROJECT_NUMBER)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the script.

    Args:
        argv: Command line arguments without the program name; None reads `sys.argv`.

    Returns:
        The process exit code: 0 on success, 1 on error.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args(argv)
    try:
        if args.board_issue is not None:
            sync_board(
                args.repo, args.project_owner, args.project_number, args.board_issue, args.dry_run
            )
        tasks, graph_issue = fetch_tasks(args.repo)
        steps, warnings = compute_steps(tasks)
        for warning in warnings:
            logger.warning("warning: %s", warning)
        if args.site is not None:
            now = datetime.datetime.now(datetime.UTC)
            write_site(args.site, site_data(tasks, args.repo, graph_issue, now))
            logger.info("site written to %s (%d tasks)", args.site, len(tasks))
        if args.steps:
            sync_steps(args.repo, args.project_owner, args.project_number, steps, args.dry_run)
        if args.dry_run:
            sys.stdout.write(render_mermaid(tasks))
            return 0
        summary = render_summary(tasks, page_url(args.repo))
        if update_graph_issue(args.repo, graph_issue, summary):
            logger.info("graph issue #%d updated (%d tasks)", graph_issue, len(tasks))
        else:
            logger.info("graph issue #%d already up to date", graph_issue)
    except TaskGraphError as error:
        logger.error("error: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
