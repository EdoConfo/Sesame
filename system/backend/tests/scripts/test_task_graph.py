"""Tests for the task graph script, offline with made-up issue data."""

from __future__ import annotations

import datetime
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "task_graph.py"
REPO = "owner/repo"
GRAPH_ISSUE = 100
TEAM_BODY = (
    "## Goal\nRecord the clips.\n\n## Depends on\n#1\n\n_Done by the team, not a code task._\n"
)
GENERATED = datetime.datetime(2026, 12, 8, 10, 30, tzinfo=datetime.UTC)


def load_script() -> ModuleType:
    """Import scripts/task_graph.py, which is not part of the package."""
    spec = importlib.util.spec_from_file_location("task_graph", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look the module up by name while the class is created.
    sys.modules["task_graph"] = module
    spec.loader.exec_module(module)
    return module


tg = load_script()


def issue(
    number: int,
    *,
    state: str = "OPEN",
    blockers: tuple[tuple[int, str], ...] = (),
    assignees: tuple[str, ...] = (),
    labels: tuple[str, ...] = ("common",),
    milestone: str | None = "M0 Setup",
    body: str = "## Goal\nSomething.\n",
    title: str | None = None,
    blocker_repo: str = REPO,
) -> dict[str, Any]:
    """Build an issue node shaped like the answer of the issues query."""
    return {
        "number": number,
        "title": title or f"Task {number}",
        "state": state,
        "body": body,
        "milestone": {"title": milestone} if milestone else None,
        "labels": {"nodes": [{"name": name} for name in labels]},
        "assignees": {"nodes": [{"login": login} for login in assignees]},
        "blockedBy": {
            "nodes": [
                {"number": n, "state": s, "repository": {"nameWithOwner": blocker_repo}}
                for n, s in blockers
            ]
        },
    }


def sample_nodes() -> list[dict[str, Any]]:
    """Return a small graph with every state, a team task and the graph issue.

    #1 done, #2 in progress (blocked by #1), #3 ready (blocked by #1),
    #4 blocked (by #2 and #3), #5 team task blocked by #4, #100 the graph issue.
    """
    return [
        issue(1, state="CLOSED", labels=("common", "critical")),
        issue(2, blockers=((1, "CLOSED"),), assignees=("alice",), labels=("voice", "bug")),
        issue(3, blockers=((1, "CLOSED"),), milestone="M1 Contracts and domain"),
        issue(4, blockers=((2, "OPEN"), (3, "OPEN")), milestone=None),
        issue(5, blockers=((4, "OPEN"),), body=TEAM_BODY, labels=("content",)),
        issue(GRAPH_ISSUE, labels=("graph",), title="Task graph", blockers=((4, "OPEN"),)),
    ]


def sample_tasks() -> list[Any]:
    """Return the tasks of `sample_nodes`."""
    return tg.select_tasks(sample_nodes(), REPO, GRAPH_ISSUE)


def test_states_follow_closed_assigned_and_blockers() -> None:
    """Closed is done, assigned is in progress, all blockers closed is ready."""
    states = {task.number: task.state for task in sample_tasks()}
    assert states == {
        1: tg.TaskState.DONE,
        2: tg.TaskState.IN_PROGRESS,
        3: tg.TaskState.READY,
        4: tg.TaskState.BLOCKED,
        5: tg.TaskState.BLOCKED,
    }


def test_graph_issue_is_excluded() -> None:
    """The pinned graph issue is not a task, even when it has blockers."""
    assert GRAPH_ISSUE not in {task.number for task in sample_tasks()}


def test_blockers_from_other_repositories_count_but_are_not_drawn() -> None:
    """An open blocker elsewhere keeps the task blocked without adding an arrow."""
    node = issue(7, blockers=((9, "OPEN"),), blocker_repo="other/repo")
    (task,) = tg.select_tasks([node], REPO, GRAPH_ISSUE)
    assert task.blockers == ()
    assert task.state is tg.TaskState.BLOCKED


def test_team_tasks_are_flagged() -> None:
    """Only a body ending with the team sentence marks a team task."""
    flags = {task.number: task.is_team_task for task in sample_tasks()}
    assert flags == {1: False, 2: False, 3: False, 4: False, 5: True}
    mentioned = tg.select_tasks(
        [issue(8, body="Not like the tasks Done by the team, not a code task.\n\nMore.")],
        REPO,
        GRAPH_ISSUE,
    )
    assert not mentioned[0].is_team_task


def test_steps_follow_the_longest_chain_of_blockers() -> None:
    """Step 1 has no blockers; a task comes one step after its latest blocker."""
    steps, warnings = tg.compute_steps(sample_tasks())
    assert steps == {1: 1, 2: 2, 3: 2, 4: 3, 5: 4}
    assert warnings == []


def test_steps_use_the_longest_path_not_the_shortest() -> None:
    """A task blocked by step 1 and step 3 tasks is at step 4."""
    nodes = [
        issue(1),
        issue(2, blockers=((1, "OPEN"),)),
        issue(3, blockers=((2, "OPEN"),)),
        issue(4, blockers=((1, "OPEN"), (3, "OPEN"))),
    ]
    steps, _ = tg.compute_steps(tg.select_tasks(nodes, REPO, GRAPH_ISSUE))
    assert steps[4] == 4


def test_dependency_cycle_is_a_warning_not_a_crash() -> None:
    """A cycle is reported once and every task still gets a step."""
    nodes = [
        issue(1, blockers=((3, "OPEN"),)),
        issue(2, blockers=((1, "OPEN"),)),
        issue(3, blockers=((2, "OPEN"),)),
        issue(4, blockers=((3, "OPEN"),)),
    ]
    steps, warnings = tg.compute_steps(tg.select_tasks(nodes, REPO, GRAPH_ISSUE))
    assert set(steps) == {1, 2, 3, 4}
    assert all(step >= 1 for step in steps.values())
    assert steps[4] > steps[3]
    assert len(warnings) == 1
    assert "cycle" in warnings[0]
    assert all(f"#{n}" in warnings[0] for n in (1, 2, 3))


def test_self_blocking_task_is_a_cycle() -> None:
    """A task blocked by itself is reported and stays at step 1."""
    steps, warnings = tg.compute_steps(
        tg.select_tasks([issue(1, blockers=((1, "OPEN"),))], REPO, GRAPH_ISSUE)
    )
    assert steps == {1: 1}
    assert len(warnings) == 1


def test_site_data_content() -> None:
    """data.json holds every field the page needs for each task."""
    data = tg.site_data(sample_tasks(), REPO, GRAPH_ISSUE, GENERATED)
    assert data["repo"] == REPO
    assert data["graphIssue"] == GRAPH_ISSUE
    assert data["generated"] == "2026-12-08T10:30:00+00:00"
    assert data["milestones"] == ["M0 Setup", "M1 Contracts and domain", "No milestone"]
    assert data["warnings"] == []
    by_number = {task["number"]: task for task in data["tasks"]}
    assert sorted(by_number) == [1, 2, 3, 4, 5]
    assert by_number[1] == {
        "number": 1,
        "title": "Task 1",
        "milestone": "M0 Setup",
        "block": "common",
        "critical": True,
        "bug": False,
        "team": False,
        "state": "done",
        "assignees": [],
        "blockers": [],
        "step": 1,
        "labels": ["common", "critical"],
        "body": "## Goal\nSomething.\n",
    }
    assert by_number[2]["assignees"] == ["alice"]
    assert by_number[2]["block"] == "voice"
    assert by_number[2]["bug"] is True
    assert by_number[2]["state"] == "progress"
    assert by_number[3]["state"] == "ready"
    assert by_number[4]["milestone"] == "No milestone"
    assert by_number[4]["blockers"] == [2, 3]
    assert by_number[4]["step"] == 3
    assert by_number[5]["team"] is True
    assert by_number[5]["block"] == "content"


def test_write_site(tmp_path: Path) -> None:
    """The page and its data go into task-graph/, next to nothing else."""
    data = tg.site_data(sample_tasks(), REPO, GRAPH_ISSUE, GENERATED)
    folder = tmp_path / "site"
    tg.write_site(folder, data)
    page = (folder / "task-graph" / "index.html").read_text(encoding="utf-8")
    assert page == tg.PAGE_TEMPLATE.read_text(encoding="utf-8")
    assert "data.json" in page
    saved = (folder / "task-graph" / "data.json").read_text(encoding="utf-8")
    assert json.loads(saved) == data
    assert sorted(p.name for p in folder.iterdir()) == ["index.html", "task-graph"]


def test_site_root_redirects_to_the_page(tmp_path: Path) -> None:
    """Old links to the root of the site reach the page with their view and filters."""
    tg.write_site(tmp_path, tg.site_data(sample_tasks(), REPO, GRAPH_ISSUE, GENERATED))
    root = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'location.replace("task-graph/" + location.hash)' in root
    assert 'content="0; url=task-graph/"' in root


def test_page_loads_only_mermaid_and_avatars() -> None:
    """The page loads only a pinned mermaid build and GitHub avatars from outside."""
    page = tg.PAGE_TEMPLATE.read_text(encoding="utf-8")
    urls = {url for url in page.split('"') if url.startswith(("http://", "https://"))}
    # The SVG namespace is an identifier, never fetched.
    urls.discard("http://www.w3.org/2000/svg")
    assert urls == {
        "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.esm.min.mjs",
        "https://avatars.githubusercontent.com/",
    }


def test_summary_has_link_and_counters() -> None:
    """The graph issue gets the page link and one counter per state."""
    summary = tg.render_summary(sample_tasks(), "https://owner.github.io/repo/")
    assert "(https://owner.github.io/repo/)" in summary
    assert "| Done | In progress | Ready | Blocked | Total |" in summary
    assert "| 1 | 1 | 1 | 2 | 5 |" in summary
    assert "mermaid" not in summary


def test_replace_graph_keeps_the_rest_of_the_body() -> None:
    """Only the text between the markers changes."""
    body = f"Intro.\n\n{tg.GRAPH_START}\nold chart\n{tg.GRAPH_END}\n\nOutro.\n"
    new = tg.replace_graph(body, "new text\n")
    assert new == f"Intro.\n\n{tg.GRAPH_START}\nnew text\n{tg.GRAPH_END}\n\nOutro.\n"


def test_replace_graph_without_markers_fails() -> None:
    """A body without the markers is an error, not a silent rewrite."""
    with pytest.raises(tg.TaskGraphError):
        tg.replace_graph("No markers here.", "text\n")


def test_page_url() -> None:
    """The page address uses the lower-case owner and the task-graph folder."""
    assert tg.page_url("EdoConfo/Sesame") == "https://edoconfo.github.io/Sesame/task-graph/"


def test_mermaid_groups_by_milestone_and_draws_arrows() -> None:
    """The dry-run chart keeps one subgraph per milestone and the arrows."""
    text = tg.render_mermaid(sample_tasks())
    assert text.startswith("flowchart LR\n")
    assert 'subgraph G0["M0 Setup"]' in text
    assert 'subgraph G2["No milestone"]' in text
    assert "  T2 --> T4" in text
    assert "T100" not in text


def step_item(item: str, number: int, current: str | None, repo: str = REPO) -> dict[str, Any]:
    """Build a project item node shaped like the answer of the project items query."""
    return {
        "id": item,
        "content": {"number": number, "repository": {"nameWithOwner": repo}},
        "fieldValueByName": {"name": current} if current else None,
    }


def test_step_changes_skip_current_values_and_report_missing_options() -> None:
    """Only wrong values change; a missing option is a warning, never created."""
    options = [{"id": "o1", "name": "1"}, {"id": "o2", "name": "2"}]
    items = [
        step_item("i1", 1, "1"),
        step_item("i2", 2, None),
        step_item("i3", 3, "1"),
        step_item("i4", 4, None, repo="other/repo"),
        {"id": "draft", "content": {}, "fieldValueByName": None},
    ]
    changes, warnings = tg.plan_step_changes(items, options, {1: 1, 2: 2, 3: 3, 4: 1}, REPO)
    assert changes == [tg.StepChange("i2", 2, "o2", 2)]
    assert len(warnings) == 1
    assert "#3" in warnings[0]
