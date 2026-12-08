"""Tests for the check script, offline, with made-up issues and trace words."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "check.py"
# Made-up words: the real list lives outside the repository.
WORDS = ["zorblax", "Quintapod"]
GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.com",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.com",
}


def load_script() -> ModuleType:
    """Import scripts/check.py, which is not part of the package."""
    spec = importlib.util.spec_from_file_location("check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look the module up by name while the class is created.
    sys.modules["check"] = module
    spec.loader.exec_module(module)
    return module


check = load_script()

ISSUE_BODY = """## Goal
Something.

## Allowed paths
- scripts/check.py
- `system/backend/tests/scripts/`
* report/chapters (only the new chapter)
- ./docs/SETUP.md

## Contract
- not/a/path.py
"""


def git(root: Path, *args: str) -> str:
    """Run git in a test repository with a fixed identity."""
    process = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **GIT_IDENTITY},
    )
    return process.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Create a repository whose ``origin/main`` is its first commit."""
    git(tmp_path, "init", "-q")
    (tmp_path / "clean.txt").write_text("nothing to see\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "chore: start")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return tmp_path


@pytest.fixture
def words_file(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Write the made-up words to a file and point the variable at it."""
    path = tmp_path_factory.mktemp("words") / "words.txt"
    path.write_text("\n".join([WORDS[0], "", f"  {WORDS[1]}  ", ""]), encoding="utf-8")
    monkeypatch.setenv(check.TRACE_WORDS_ENV, str(path))
    return path


# Allowed paths parser.


def test_parse_allowed_paths_reads_only_its_section() -> None:
    """Bullets of other sections, backticks, notes and ./ prefixes are handled."""
    assert check.parse_allowed_paths(ISSUE_BODY) == [
        "scripts/check.py",
        "system/backend/tests/scripts/",
        "report/chapters",
        "docs/SETUP.md",
    ]


def test_parse_allowed_paths_handles_windows_line_endings() -> None:
    """Bodies edited on Windows keep working."""
    body = ISSUE_BODY.replace("\n", "\r\n")
    assert check.parse_allowed_paths(body)[0] == "scripts/check.py"


def test_parse_allowed_paths_without_section_is_empty() -> None:
    """An issue without the section allows nothing."""
    assert check.parse_allowed_paths("## Goal\n- scripts/check.py\n") == []


# Path matching.


@pytest.mark.parametrize(
    ("path", "allowed", "expected"),
    [
        ("scripts/check.py", ["scripts/check.py"], True),
        ("scripts/check.pyc", ["scripts/check.py"], False),
        ("scripts/task_graph.py", ["scripts/check.py"], False),
        ("system/frontend/src/main.tsx", ["system/frontend/"], True),
        ("system/frontend/src/a/b/c.ts", ["system/frontend/"], True),
        ("system/frontend/src/a/b/c.ts", ["system/frontend/src/a"], True),
        ("system/frontend-old/x.ts", ["system/frontend"], False),
        ("system/frontend", ["system/frontend/"], True),
        ("system/backend/tests/test_x.py", ["system/backend/tests/test_*.py"], True),
        ("system/backend/src/x.py", ["system/backend/tests/test_*.py"], False),
        ("README.md", [], False),
    ],
)
def test_is_allowed(path: str, allowed: list[str], expected: bool) -> None:
    """Files match exactly, folders match at any depth, globs match as patterns."""
    assert check.is_allowed(path, allowed) is expected


def test_outside_scope_lists_every_uncovered_file_once() -> None:
    """Every file outside the allowed paths is reported, sorted and unique."""
    changed = ["scripts/check.py", "README.md", "assets/x.tex", "README.md"]
    assert check.outside_scope(changed, ["scripts/"]) == ["README.md", "assets/x.tex"]


# Which optional parts run.


def test_touches_matches_folder_prefixes() -> None:
    """Frontend and LaTeX checks run only for their folders."""
    assert check.touches(["system/frontend/src/a.ts"], [check.FRONTEND_PREFIX])
    assert not check.touches(["system/backend/a.py"], [check.FRONTEND_PREFIX])
    assert check.touches(["assets/references.bib"], check.LATEX_PREFIXES)
    assert not check.touches(["scripts/check.py"], check.LATEX_PREFIXES)


def test_untouched_parts_are_skipped(tmp_path: Path) -> None:
    """Nothing is built when the changes do not touch the frontend or the documents."""
    changed = ["scripts/check.py"]
    assert [r.status for r in check.frontend_checks(changed, tmp_path)] == [check.Status.SKIPPED]
    assert [r.status for r in check.latex_checks(changed, tmp_path)] == [check.Status.SKIPPED]


def test_missing_parts_are_skipped_not_failed(tmp_path: Path) -> None:
    """Parts that do not exist yet are skipped with a note."""
    frontend = check.frontend_checks(["system/frontend/src/a.ts"], tmp_path)
    latex = check.latex_checks(["report/main.tex"], tmp_path)
    backend = check.backend_checks(tmp_path)
    for result in [*frontend, *latex, *backend]:
        assert result.status is check.Status.SKIPPED
        assert "does not exist yet" in result.detail


def test_latex_is_skipped_with_a_warning_without_latexmk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing latexmk skips the build instead of failing it."""
    (tmp_path / "report").mkdir()
    (tmp_path / "report" / "main.tex").write_text("", encoding="utf-8")
    real_find_tool = check.find_tool
    monkeypatch.setattr(
        check, "find_tool", lambda name: None if name == "latexmk" else real_find_tool(name)
    )
    report, slides = check.latex_checks(["report/main.tex"], tmp_path)
    assert report.status is check.Status.SKIPPED
    assert "latexmk is not installed" in report.detail
    assert "does not exist yet" in slides.detail


def test_import_linter_configuration_is_detected(tmp_path: Path) -> None:
    """import-linter runs only once contracts are configured."""
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[tool.ruff]\nline-length = 100\n", encoding="utf-8")
    assert not check.import_linter_configured(tmp_path)
    pyproject.write_text('[tool.importlinter]\nroot_package = "x"\n', encoding="utf-8")
    assert check.import_linter_configured(tmp_path)


# Scope check.


def test_scope_check_fails_on_files_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check reads the issue and fails on any file outside its allowed paths."""
    monkeypatch.setattr(check, "read_issue_body", lambda issue, root: ISSUE_BODY)
    inside = check.scope_check(2, ["scripts/check.py", "report/chapters/a.tex"], tmp_path)
    outside = check.scope_check(2, ["scripts/check.py", "README.md"], tmp_path)
    assert inside.status is check.Status.PASSED
    assert outside.status is check.Status.FAILED


def test_scope_check_fails_without_allowed_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An issue without allowed paths cannot pass the scope check."""
    monkeypatch.setattr(check, "read_issue_body", lambda issue, root: "## Goal\nx\n")
    assert check.scope_check(2, [], tmp_path).status is check.Status.FAILED


def test_scope_check_skipped_without_issue(tmp_path: Path) -> None:
    """Without --issue the scope check is skipped, not passed silently."""
    assert check.scope_check(None, ["x"], tmp_path).status is check.Status.SKIPPED


# Changed files.


def test_changed_files_include_commits_staged_unstaged_and_untracked(repo: Path) -> None:
    """Every kind of change counts, renames on both sides."""
    (repo / "committed.txt").write_text("a\n", encoding="utf-8")
    git(repo, "add", "committed.txt")
    git(repo, "commit", "-q", "-m", "feat: add file")
    git(repo, "mv", "clean.txt", "renamed.txt")
    (repo / "committed.txt").write_text("b\n", encoding="utf-8")
    (repo / "new.txt").write_text("c\n", encoding="utf-8")
    assert check.changed_files(repo) == ["clean.txt", "committed.txt", "new.txt", "renamed.txt"]


# Trace check.


def test_read_trace_words_ignores_blank_lines(words_file: Path) -> None:
    """Words are stripped and blank lines dropped."""
    assert check.read_trace_words(words_file) == WORDS


def test_words_in_text_ignores_case() -> None:
    """A word is found whatever its case."""
    assert check.words_in_text("Fixed the ZORBLAX bug", WORDS) == ["zorblax"]
    assert check.words_in_text("nothing here", WORDS) == []


def test_trace_check_skipped_without_variable(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the variable the check is skipped with a warning."""
    monkeypatch.delenv(check.TRACE_WORDS_ENV, raising=False)
    result = check.trace_check(repo)
    assert result.status is check.Status.SKIPPED
    assert "WARNING" in result.detail


@pytest.mark.usefixtures("words_file")
def test_trace_check_passes_on_a_clean_repository(repo: Path) -> None:
    """No word in files or messages means the check passes."""
    assert check.trace_check(repo).status is check.Status.PASSED


@pytest.mark.usefixtures("words_file")
def test_trace_check_finds_words_in_tracked_files(repo: Path) -> None:
    """A tracked file containing a word fails the check, whatever the case."""
    (repo / "notes.txt").write_text("written with quintapod\n", encoding="utf-8")
    git(repo, "add", "notes.txt")
    assert check.traces_in_files(WORDS, repo) == ["notes.txt:1:written with quintapod"]
    assert check.trace_check(repo).status is check.Status.FAILED


@pytest.mark.usefixtures("words_file")
def test_trace_check_ignores_untracked_files(repo: Path) -> None:
    """Only tracked files are searched."""
    (repo / "scratch.txt").write_text("zorblax\n", encoding="utf-8")
    assert check.trace_check(repo).status is check.Status.PASSED


@pytest.mark.usefixtures("words_file")
def test_trace_check_finds_words_in_commit_messages(repo: Path) -> None:
    """A commit since origin/main whose message has a word fails the check."""
    git(repo, "commit", "-q", "--allow-empty", "-m", "fix: tidy\n\nThanks Zorblax.")
    found = check.traces_in_commits(WORDS, repo)
    assert len(found) == 1
    assert found[0].endswith(": fix: tidy")
    assert check.trace_check(repo).status is check.Status.FAILED


def test_trace_check_fails_on_unreadable_file(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A variable pointing to a missing file is an error, not a pass."""
    missing = tmp_path_factory.mktemp("none") / "missing.txt"
    monkeypatch.setenv(check.TRACE_WORDS_ENV, str(missing))
    assert check.trace_check(repo).status is check.Status.FAILED


# Summary and exit code.


def test_summarize_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    """Only a failed check makes the exit code non-zero; skips do not."""
    passed = check.Result("a", check.Status.PASSED)
    skipped = check.Result("b", check.Status.SKIPPED, "not there")
    failed = check.Result("c", check.Status.FAILED, "exit code 1")
    assert check.summarize([passed, skipped]) == 0
    assert check.summarize([passed, failed]) == 1
    output = capsys.readouterr().out
    assert "SKIP  b: not there" in output
    assert "FAIL  c: exit code 1" in output
