# pyright: strict
"""Run every check needed before a commit reaches ``main``.

The script runs, in order:

* the scope check: every changed file must be under the ``## Allowed paths``
  of the issue given with ``--issue``, read with ``gh issue view``;
* the trace check: no forbidden word may appear in tracked files or in the
  commit messages since ``origin/main``; the words are read, one per line, from
  a file outside the repository named by the ``SESAME_TRACE_WORDS`` variable;
* the backend checks: uv sync with every extra, ruff format, ruff lint,
  pyright, import-linter (when it is configured) and pytest;
* the frontend checks, only when the changes touch ``system/frontend/``;
* the LaTeX build of ``report/`` and ``slides/``, only when the changes touch
  ``report/``, ``slides/`` or ``assets/``.

Checks of parts that do not exist yet are skipped with a note. The exit code is
0 only when no check fails.

Usage, from the repository root:
    uv run --project system/backend python scripts/check.py --issue 42
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = Path("system") / "backend"
FRONTEND_DIR = Path("system") / "frontend"
FRONTEND_PREFIX = "system/frontend/"
LATEX_PROJECTS = ("report", "slides")
LATEX_PREFIXES = ("report/", "slides/", "assets/")
BASE_REF = "origin/main"
TRACE_WORDS_ENV = "SESAME_TRACE_WORDS"
ALLOWED_PATHS_HEADING = "## Allowed paths"
GLOB_CHARACTERS = frozenset("*?[")

# A bullet is "- item" or "* item"; the item may be wrapped in backticks and
# followed by an explanation, so only its first word is the path.
BULLET_PATTERN = re.compile(r"^\s*[-*+]\s+(?:\[[ xX]\]\s+)?(?P<item>\S.*)$")


class CheckError(Exception):
    """Raised when a check cannot even be run, for example a missing tool."""


class Status(Enum):
    """Outcome of a single check."""

    PASSED = "PASS"
    FAILED = "FAIL"
    SKIPPED = "SKIP"


@dataclass(frozen=True)
class Result:
    """Outcome of a single check, with a short explanation.

    Attributes:
        name: Short name of the check, shown in the summary.
        status: Whether the check passed, failed or was skipped.
        detail: One line explaining a failure or a skip; empty when it passed.
    """

    name: str
    status: Status
    detail: str = ""


# Allowed paths and scope.


def parse_allowed_paths(body: str) -> list[str]:
    """Extract the bullet list under the ``## Allowed paths`` heading of an issue.

    Args:
        body: Markdown body of the issue.

    Returns:
        The paths in the order they appear, with backticks and any leading
        ``./`` removed; empty when the section is missing or has no bullets.
    """
    paths: list[str] = []
    inside = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            inside = stripped.rstrip() == ALLOWED_PATHS_HEADING
            continue
        if not inside:
            continue
        match = BULLET_PATTERN.match(line)
        if match is None:
            continue
        path = match.group("item").split()[0].strip("`")
        path = path.removeprefix("./")
        if path:
            paths.append(path)
    return paths


def is_allowed(path: str, allowed: Iterable[str]) -> bool:
    """Tell whether a changed file is covered by one of the allowed paths.

    An allowed path covers itself and, as a folder, everything below it at any
    depth, with or without a trailing slash; an entry with ``*``, ``?`` or
    ``[`` is matched as a glob pattern.

    Args:
        path: Changed file, relative to the repository root, with ``/``.
        allowed: Allowed paths from the issue.

    Returns:
        True if at least one allowed path covers the file.
    """
    for entry in allowed:
        if GLOB_CHARACTERS & set(entry):
            if fnmatch.fnmatchcase(path, entry):
                return True
            continue
        folder = entry.rstrip("/")
        if path == folder or path.startswith(folder + "/"):
            return True
    return False


def outside_scope(changed: Iterable[str], allowed: Sequence[str]) -> list[str]:
    """List the changed files that no allowed path covers.

    Args:
        changed: Changed files, relative to the repository root.
        allowed: Allowed paths from the issue.

    Returns:
        The uncovered files, sorted.
    """
    return sorted(path for path in set(changed) if not is_allowed(path, allowed))


# Commands.


def find_tool(name: str) -> str | None:
    """Find an executable on the PATH, including ``.cmd`` wrappers on Windows.

    Args:
        name: Name of the tool without extension, e.g. ``npm``.

    Returns:
        The full path of the executable, or None if it is not installed.
    """
    return shutil.which(name)


def capture(args: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a command and capture its output as text.

    Args:
        args: Command and arguments; the first one is looked up on the PATH.
        cwd: Folder to run the command in.

    Returns:
        The finished process, whatever its exit code.

    Raises:
        CheckError: If the command is not installed.
    """
    executable = find_tool(args[0])
    if executable is None:
        raise CheckError(f"'{args[0]}' is not installed or not on the PATH")
    return subprocess.run(
        [executable, *args[1:]],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def git_lines(args: Sequence[str], root: Path) -> list[str]:
    """Run a git command and return the non-empty lines it prints.

    Args:
        args: Git arguments, without ``git``.
        root: Repository root.

    Returns:
        The lines of standard output, stripped, without empty ones.

    Raises:
        CheckError: If git is missing or the command fails.
    """
    process = capture(["git", *args], root)
    if process.returncode != 0:
        raise CheckError(f"git {' '.join(args)} failed: {process.stderr.strip()}")
    return [line.strip() for line in process.stdout.splitlines() if line.strip()]


def changed_files(root: Path, base: str = BASE_REF) -> list[str]:
    """List every file changed on this branch or in the working folder.

    Renames are split into a deletion and an addition, so both paths count.
    Untracked files that git does not ignore count too: they are about to be
    committed or should not be there.

    Args:
        root: Repository root.
        base: Reference the branch started from.

    Returns:
        The changed paths, relative to the root, with ``/``, sorted and unique.

    Raises:
        CheckError: If git fails, for example when ``base`` does not exist.
    """
    files: set[str] = set()
    files.update(git_lines(["diff", "--name-only", "--no-renames", f"{base}...HEAD"], root))
    files.update(git_lines(["diff", "--name-only", "--no-renames", "--cached"], root))
    files.update(git_lines(["diff", "--name-only", "--no-renames"], root))
    files.update(git_lines(["ls-files", "--others", "--exclude-standard"], root))
    return sorted(files)


def run_step(name: str, args: Sequence[str], cwd: Path) -> Result:
    """Run one check command, showing its output as it goes.

    Args:
        name: Short name of the check, shown in the summary.
        args: Command and arguments; the first one is looked up on the PATH.
        cwd: Folder to run the command in.

    Returns:
        PASSED if the command exits with 0, FAILED otherwise or if it is missing.
    """
    print(f"\n==> {name}: {' '.join(args)}", flush=True)
    executable = find_tool(args[0])
    if executable is None:
        return Result(name, Status.FAILED, f"'{args[0]}' is not installed or not on the PATH")
    code = subprocess.run([executable, *args[1:]], cwd=cwd, check=False).returncode
    if code != 0:
        return Result(name, Status.FAILED, f"exit code {code}")
    return Result(name, Status.PASSED)


# Scope check.


def read_issue_body(issue: int, root: Path) -> str:
    """Read the body of an issue with the GitHub command line.

    Args:
        issue: Issue number.
        root: Repository root, so that ``gh`` picks the right repository.

    Returns:
        The Markdown body of the issue.

    Raises:
        CheckError: If ``gh`` is missing or the issue cannot be read.
    """
    process = capture(["gh", "issue", "view", str(issue), "--json", "body", "--jq", ".body"], root)
    if process.returncode != 0:
        raise CheckError(f"cannot read issue #{issue}: {process.stderr.strip()}")
    return process.stdout


def scope_check(issue: int | None, changed: Sequence[str], root: Path) -> Result:
    """Fail if a changed file is outside the allowed paths of the issue.

    Args:
        issue: Issue number, or None to skip the check.
        changed: Changed files, relative to the repository root.
        root: Repository root.

    Returns:
        The result of the check.
    """
    name = "scope"
    if issue is None:
        return Result(name, Status.SKIPPED, "no --issue given, allowed paths not checked")
    print(f"\n==> {name}: allowed paths of issue #{issue}", flush=True)
    try:
        allowed = parse_allowed_paths(read_issue_body(issue, root))
    except CheckError as error:
        return Result(name, Status.FAILED, str(error))
    if not allowed:
        return Result(name, Status.FAILED, f"issue #{issue} has no '{ALLOWED_PATHS_HEADING}' list")
    outside = outside_scope(changed, allowed)
    for path in outside:
        print(f"outside the allowed paths: {path}")
    if outside:
        return Result(
            name, Status.FAILED, f"{len(outside)} changed file(s) outside the allowed paths"
        )
    return Result(name, Status.PASSED)


# Trace check.


def read_trace_words(path: Path) -> list[str]:
    """Read the forbidden words, one per line, ignoring blank lines.

    Args:
        path: Local file outside the repository.

    Returns:
        The words, stripped, in the order they appear.

    Raises:
        CheckError: If the file cannot be read.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise CheckError(f"cannot read the trace words file: {error}") from error
    return [line.strip() for line in text.splitlines() if line.strip()]


def words_in_text(text: str, words: Iterable[str]) -> list[str]:
    """List the words that appear in a text, ignoring case.

    Args:
        text: Text to search, e.g. a commit message.
        words: Words to look for, as plain substrings.

    Returns:
        The words found, in the order given.
    """
    folded = text.casefold()
    return [word for word in words if word.casefold() in folded]


def traces_in_files(words: Sequence[str], root: Path) -> list[str]:
    """Search the tracked files for any of the words, ignoring case.

    Args:
        words: Words to look for, as plain substrings.
        root: Repository root.

    Returns:
        The ``path:line:text`` lines git grep reports; empty if none.

    Raises:
        CheckError: If git grep fails.
    """
    patterns = [argument for word in words for argument in ("-e", word)]
    process = capture(["git", "grep", "-n", "-i", "-F", *patterns], root)
    # git grep exits with 1 when nothing matches.
    if process.returncode == 1:
        return []
    if process.returncode != 0:
        raise CheckError(f"git grep failed: {process.stderr.strip()}")
    return [line for line in process.stdout.splitlines() if line.strip()]


def traces_in_commits(words: Sequence[str], root: Path, base: str = BASE_REF) -> list[str]:
    """List the commits since ``base`` whose message contains any of the words.

    Args:
        words: Words to look for, as plain substrings.
        root: Repository root.
        base: Reference the branch started from.

    Returns:
        One ``<short hash>: <subject>`` line per offending commit.

    Raises:
        CheckError: If git fails.
    """
    found: list[str] = []
    for commit in git_lines(["rev-list", f"{base}..HEAD"], root):
        message = capture(["git", "log", "-1", "--format=%B", commit], root).stdout
        if words_in_text(message, words):
            subject = message.strip().splitlines()[0] if message.strip() else ""
            found.append(f"{commit[:9]}: {subject}")
    return found


def trace_check(root: Path, base: str = BASE_REF) -> Result:
    """Fail if a forbidden word appears in tracked files or commit messages.

    Args:
        root: Repository root.
        base: Reference the branch started from.

    Returns:
        The result of the check; SKIPPED when ``SESAME_TRACE_WORDS`` is not set.
    """
    name = "traces"
    words_file = os.environ.get(TRACE_WORDS_ENV, "").strip()
    if not words_file:
        return Result(
            name, Status.SKIPPED, f"WARNING: {TRACE_WORDS_ENV} is not set, traces not checked"
        )
    print(f"\n==> {name}: words from {TRACE_WORDS_ENV}", flush=True)
    try:
        words = read_trace_words(Path(words_file))
        if not words:
            return Result(name, Status.FAILED, f"the file named by {TRACE_WORDS_ENV} is empty")
        in_files = traces_in_files(words, root)
        in_commits = traces_in_commits(words, root, base)
    except CheckError as error:
        return Result(name, Status.FAILED, str(error))
    for line in in_files:
        print(f"in a tracked file: {line}")
    for line in in_commits:
        print(f"in a commit message: {line}")
    if in_files or in_commits:
        return Result(
            name,
            Status.FAILED,
            f"{len(in_files)} line(s) in tracked files, {len(in_commits)} commit message(s)",
        )
    return Result(name, Status.PASSED)


# Backend, frontend and LaTeX checks.


def import_linter_configured(backend: Path) -> bool:
    """Tell whether import-linter has contracts configured for the backend.

    Args:
        backend: Backend folder.

    Returns:
        True if ``.importlinter``, ``setup.cfg`` or ``pyproject.toml`` configures it.
    """
    if (backend / ".importlinter").is_file():
        return True
    setup_cfg = backend / "setup.cfg"
    if setup_cfg.is_file() and "[importlinter]" in setup_cfg.read_text(encoding="utf-8"):
        return True
    pyproject = backend / "pyproject.toml"
    if not pyproject.is_file():
        return False
    with pyproject.open("rb") as handle:
        tool = tomllib.load(handle).get("tool", {})
    return isinstance(tool, dict) and "importlinter" in tool


def backend_checks(root: Path) -> list[Result]:
    """Run ruff, pyright, import-linter and pytest on the backend.

    Args:
        root: Repository root.

    Returns:
        One result per check.
    """
    backend = root / BACKEND_DIR
    if not (backend / "pyproject.toml").is_file():
        return [Result("backend", Status.SKIPPED, "system/backend does not exist yet")]
    # Tests and type checks import the optional libraries of every adapter.
    sync = run_step("uv sync", ["uv", "sync", "--all-extras"], backend)
    if sync.status is Status.FAILED:
        return [sync]
    results = [
        sync,
        run_step("ruff format", ["uv", "run", "ruff", "format", "--check", "."], backend),
        run_step("ruff lint", ["uv", "run", "ruff", "check", "."], backend),
        run_step("pyright", ["uv", "run", "pyright"], backend),
    ]
    if import_linter_configured(backend):
        results.append(run_step("import-linter", ["uv", "run", "lint-imports"], backend))
    else:
        results.append(Result("import-linter", Status.SKIPPED, "no contracts configured yet"))
    results.append(run_step("pytest", ["uv", "run", "pytest"], backend))
    return results


def touches(changed: Iterable[str], prefixes: Sequence[str]) -> bool:
    """Tell whether any changed file starts with one of the prefixes.

    Args:
        changed: Changed files, relative to the repository root, with ``/``.
        prefixes: Folder prefixes ending with ``/``.

    Returns:
        True if at least one file is under one of the folders.
    """
    return any(path.startswith(tuple(prefixes)) for path in changed)


def frontend_checks(changed: Sequence[str], root: Path) -> list[Result]:
    """Install, lint, type-check, test and build the frontend if it was touched.

    Args:
        changed: Changed files, relative to the repository root.
        root: Repository root.

    Returns:
        One result per check, or a single SKIPPED result.
    """
    if not touches(changed, [FRONTEND_PREFIX]):
        return [Result("frontend", Status.SKIPPED, "system/frontend/ not touched")]
    frontend = root / FRONTEND_DIR
    if not (frontend / "package.json").is_file():
        return [Result("frontend", Status.SKIPPED, "system/frontend does not exist yet")]
    steps = [
        ("npm ci", ["npm", "ci"]),
        ("npm lint", ["npm", "run", "lint"]),
        ("npm typecheck", ["npm", "run", "typecheck"]),
        ("npm test", ["npm", "test"]),
        ("npm build", ["npm", "run", "build"]),
    ]
    results: list[Result] = []
    for name, args in steps:
        result = run_step(name, args, frontend)
        results.append(result)
        # Without dependencies every later step would fail for the same reason.
        if name == "npm ci" and result.status is Status.FAILED:
            break
    return results


def latex_checks(changed: Sequence[str], root: Path) -> list[Result]:
    """Build the report and the slides if they or the shared assets were touched.

    Args:
        changed: Changed files, relative to the repository root.
        root: Repository root.

    Returns:
        One result per document.
    """
    if not touches(changed, LATEX_PREFIXES):
        return [Result("latex", Status.SKIPPED, "report/, slides/ and assets/ not touched")]
    results: list[Result] = []
    has_latexmk = find_tool("latexmk") is not None
    for project in LATEX_PROJECTS:
        name = f"latex {project}"
        folder = root / project
        if not (folder / "main.tex").is_file():
            results.append(Result(name, Status.SKIPPED, f"{project}/main.tex does not exist yet"))
        elif not has_latexmk:
            results.append(
                Result(name, Status.SKIPPED, "WARNING: latexmk is not installed, not built")
            )
        else:
            args = [
                "latexmk",
                "-pdf",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-outdir=build",
                "main.tex",
            ]
            results.append(run_step(name, args, folder))
    return results


# Command line.


def summarize(results: Sequence[Result]) -> int:
    """Print one line per check and choose the exit code.

    Args:
        results: Results of every check, in the order they ran.

    Returns:
        0 if no check failed, 1 otherwise.
    """
    print("\nSummary:")
    for result in results:
        detail = f": {result.detail}" if result.detail else ""
        print(f"  {result.status.value}  {result.name}{detail}")
    failed = sum(result.status is Status.FAILED for result in results)
    print("All checks passed." if failed == 0 else f"{failed} check(s) failed.")
    return 0 if failed == 0 else 1


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Arguments without the program name, or None for ``sys.argv``.

    Returns:
        The parsed arguments.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--issue",
        type=int,
        help="issue whose allowed paths the changes must stay in (scope check skipped if absent)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run every check and return the exit code.

    Args:
        argv: Arguments without the program name, or None for ``sys.argv``.

    Returns:
        0 if no check failed, 1 otherwise.
    """
    args = parse_args(argv)
    root = REPO_ROOT
    try:
        changed = changed_files(root)
    except CheckError as error:
        return summarize([Result("changed files", Status.FAILED, str(error))])
    print(f"{len(changed)} changed file(s) since {BASE_REF}.")
    results = [scope_check(args.issue, changed, root), trace_check(root)]
    results.extend(backend_checks(root))
    results.extend(frontend_checks(changed, root))
    results.extend(latex_checks(changed, root))
    return summarize(results)


if __name__ == "__main__":
    sys.exit(main())
