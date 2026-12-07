# pyright: strict
"""Keep the project board and the pinned task graph issue up to date.

The script has two jobs, both driven by the GitHub API through the `gh` command:

* with ``--board-issue N`` it adds issue N to the project board if it is missing
  and sets its Status to ``Todo`` or ``In progress`` from its assignees;
* it regenerates a mermaid flowchart of every task issue from the native
  "blocked by" relationships and writes it into the pinned ``Task graph`` issue,
  between the ``<!-- graph:start -->`` and ``<!-- graph:end -->`` markers.

Project calls use the token in the ``PROJECT_TOKEN`` environment variable when it
is set, because the default workflow token cannot reach a user-owned project; the
other calls use the normal ``gh`` authentication.

Usage, from the repository root:
    uv run --no-project python scripts/task_graph.py --dry-run
    uv run --no-project python scripts/task_graph.py
    uv run --no-project python scripts/task_graph.py --board-issue 42
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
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
PROJECT_TOKEN_ENV = "PROJECT_TOKEN"
NO_MILESTONE = "No milestone"
# GraphQL connections return at most 100 nodes per page.
PAGE_SIZE = 100
# A task with more blockers than this would be far too big for one session.
MAX_BLOCKERS = 50
MAX_PROJECT_ITEMS = 20

ISSUES_QUERY = """
query($owner: String!, $name: String!, $cursor: String, $pageSize: Int!, $maxBlockers: Int!) {
  repository(owner: $owner, name: $name) {
    pinnedIssues(first: 3) { nodes { issue { number title } } }
    issues(first: $pageSize, after: $cursor, states: [OPEN, CLOSED]) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        state
        milestone { title }
        assignees(first: 1) { totalCount }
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

SET_STATUS_MUTATION = """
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


@dataclass(frozen=True)
class Task:
    """One task issue with what the graph needs to know about it.

    Attributes:
        number: Issue number.
        title: Issue title.
        is_open: Whether the issue is open.
        is_assigned: Whether the issue has at least one assignee.
        milestone: Milestone title, or None when the issue has no milestone.
        blockers: Numbers of the issues of the same repository blocking this one.
        open_blockers: How many blocking issues, from any repository, are still open.
    """

    number: int
    title: str
    is_open: bool
    is_assigned: bool
    milestone: str | None
    blockers: tuple[int, ...]
    open_blockers: int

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
    return Task(
        number=int(node["number"]),
        title=str(node["title"]),
        is_open=node["state"] == "OPEN",
        is_assigned=int(node["assignees"]["totalCount"]) > 0,
        milestone=str(milestone["title"]) if milestone else None,
        blockers=tuple(
            sorted(
                int(blocker["number"])
                for blocker in blocker_nodes
                if blocker["repository"]["nameWithOwner"].lower() == repo.lower()
            )
        ),
        open_blockers=sum(1 for blocker in blocker_nodes if blocker["state"] == "OPEN"),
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
    tasks = [parse_task(node, repo) for node in nodes if int(node["number"]) != graph_issue]
    return sorted(tasks, key=lambda task: task.number), graph_issue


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


def replace_graph(body: str, mermaid: str) -> str:
    """Replace the text between the graph markers, keeping the rest of the body.

    Args:
        body: Current body of the graph issue.
        mermaid: Mermaid text from `render_mermaid`.

    Returns:
        The new body.

    Raises:
        TaskGraphError: If the markers are missing or out of order.
    """
    pattern = re.compile(re.escape(GRAPH_START) + r".*?" + re.escape(GRAPH_END), re.DOTALL)
    if not pattern.search(body):
        raise TaskGraphError(f"the graph issue body has no {GRAPH_START} ... {GRAPH_END} block")
    block = f"{GRAPH_START}\n```mermaid\n{mermaid}```\n{GRAPH_END}"
    return pattern.sub(lambda _: block, body, count=1)


def update_graph_issue(repo: str, issue: int, mermaid: str) -> bool:
    """Write the graph into the graph issue if it changed.

    Args:
        repo: Repository as ``owner/name``.
        issue: Number of the graph issue.
        mermaid: Mermaid text from `render_mermaid`.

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
    new_body = replace_graph(body.replace("\r\n", "\n"), mermaid)
    if new_body == body.replace("\r\n", "\n"):
        return False
    run_gh(["-X", "PATCH", f"repos/{repo}/issues/{issue}"], {"body": new_body})
    return True


def find_option(options: list[dict[str, Any]], wanted: str) -> str:
    """Return the identifier of a single-select option, ignoring case.

    Args:
        options: Options of the Status field.
        wanted: Option name, e.g. ``In progress``.

    Returns:
        The option identifier.

    Raises:
        TaskGraphError: If no option has that name.
    """
    for option in options:
        if str(option["name"]).casefold() == wanted.casefold():
            return str(option["id"])
    names = ", ".join(str(option["name"]) for option in options)
    raise TaskGraphError(f"the {STATUS_FIELD} field has no option {wanted!r} (found: {names})")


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
        SET_STATUS_MUTATION,
        {
            "project": board_project["id"],
            "item": item,
            "field": board_project["field"]["id"],
            "option": option,
        },
        token,
    )
    logger.info("issue #%d set to %s", issue, status)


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
        mermaid = render_mermaid(tasks)
        if args.dry_run:
            sys.stdout.write(mermaid)
            return 0
        if update_graph_issue(args.repo, graph_issue, mermaid):
            logger.info("graph issue #%d updated (%d tasks)", graph_issue, len(tasks))
        else:
            logger.info("graph issue #%d already up to date", graph_issue)
    except TaskGraphError as error:
        logger.error("error: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
