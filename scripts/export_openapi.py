# pyright: strict
"""Export the OpenAPI schema of the backend to the file the frontend client is generated from.

The schema is built from the FastAPI app in memory: no server is started and, since the app
loads its settings and adapters only when it starts, no model or configuration file is needed.
Keys are sorted and line endings are always LF, so the same code gives the same file on every
computer and a changed file in a diff means a changed API.

The JSON is laid out as Prettier formats it with the frontend settings, so the file passes the
frontend lint without being reformatted: objects are always expanded, and an array of plain
values stays on one line when it fits in the print width.

Usage, from the repository root:
    uv run --project system/backend python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TypeAlias

from sesame.api.main import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = REPO_ROOT / "system" / "frontend"
OUTPUT_PATH = FRONTEND_DIR / "openapi.json"
PRETTIER_CONFIG_PATH = FRONTEND_DIR / ".prettierrc.json"
PRETTIER_DEFAULT_PRINT_WIDTH = 80
INDENT = "  "
KEY_SEPARATOR = ": "
ITEM_SEPARATOR = ", "

Json: TypeAlias = "dict[str, Json] | list[Json] | str | int | float | bool | None"


def build_schema() -> dict[str, Json]:
    """Build the OpenAPI schema of the backend app without starting it.

    Returns:
        The OpenAPI schema as a JSON-compatible dictionary.
    """
    return create_app().openapi()


def read_print_width(config_path: Path) -> int:
    """Read the line width Prettier formats the frontend files to.

    Args:
        config_path: The Prettier configuration of the frontend.

    Returns:
        The `printWidth` of the configuration, or Prettier's default when it is not set.
    """
    if not config_path.is_file():
        return PRETTIER_DEFAULT_PRINT_WIDTH
    config: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
    return int(config.get("printWidth", PRETTIER_DEFAULT_PRINT_WIDTH))


def _is_number(value: Json) -> bool:
    """Tell whether a value is a JSON number (booleans are not)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _can_be_one_line(items: list[Json]) -> bool:
    """Tell whether Prettier may print an array on one line, if it fits.

    Expanded objects never fit on one line, and, as in Prettier, an array of two or more
    arrays that each hold two or more items is always broken.
    """
    nested: list[list[Json]] = [item for item in items if isinstance(item, list)]
    if any(isinstance(item, dict) and item for item in items):
        return False
    if len(items) > 1 and len(nested) == len(items) and all(len(n) > 1 for n in nested):
        return False
    return all(_can_be_one_line(n) for n in nested)


def _one_line(value: Json) -> str:
    """Render a value that fits on one line: a scalar, an empty object or a flat array."""
    if isinstance(value, list):
        return "[" + ITEM_SEPARATOR.join(_one_line(item) for item in value) + "]"
    # ASCII escapes keep every character one column wide, so line lengths match Prettier's.
    return json.dumps(value)


def _fill_numbers(items: list[Json], depth: int, width: int) -> str:
    """Render a long array of numbers as Prettier does: as many per line as fit."""
    inner = INDENT * (depth + 1)
    lines: list[str] = []
    current = inner + _one_line(items[0])
    for index, item in enumerate(items[1:], start=1):
        text = _one_line(item)
        # The comma after an item counts as part of it, as in Prettier.
        comma = 0 if index == len(items) - 1 else 1
        if len(current) + len(ITEM_SEPARATOR) + len(text) + comma <= width:
            current += ITEM_SEPARATOR + text
        else:
            lines.append(current + ",")
            current = inner + text
    lines.append(current)
    return "[\n" + "\n".join(lines) + "\n" + INDENT * depth + "]"


def _render(value: Json, depth: int, column: int, tail: int, width: int) -> str:
    """Render one JSON value as Prettier lays it out.

    Args:
        value: The value to render.
        depth: Nesting level of the line the value starts on.
        column: Characters already on that line before the value.
        tail: Characters that follow the value on its last line (1 for a comma, else 0).
        width: Maximum line length for a one-line array, in characters.

    Returns:
        The rendered value, without a trailing newline.
    """
    inner = INDENT * (depth + 1)
    closing = INDENT * depth
    if isinstance(value, dict) and value:
        keys = sorted(value)
        lines: list[str] = []
        for index, key in enumerate(keys):
            prefix = inner + json.dumps(key) + KEY_SEPARATOR
            comma = "," if index < len(keys) - 1 else ""
            rendered = _render(value[key], depth + 1, len(prefix), len(comma), width)
            lines.append(prefix + rendered + comma)
        return "{\n" + "\n".join(lines) + "\n" + closing + "}"
    if isinstance(value, list) and value:
        items = value
        if _can_be_one_line(items):
            one_line = _one_line(items)
            if column + len(one_line) + tail <= width:
                return one_line
            if all(_is_number(item) for item in items):
                return _fill_numbers(items, depth, width)
        lines = []
        for index, item in enumerate(items):
            comma = "," if index < len(items) - 1 else ""
            lines.append(inner + _render(item, depth + 1, len(inner), len(comma), width) + comma)
        return "[\n" + "\n".join(lines) + "\n" + closing + "]"
    return _one_line(value)


def render_schema(schema: dict[str, Json], width: int) -> str:
    """Turn the schema into deterministic JSON text.

    Args:
        schema: The OpenAPI schema.
        width: Maximum line length for a one-line array, in characters.

    Returns:
        The schema as JSON with sorted keys, ending with a newline.
    """
    return _render(schema, 0, 0, 0, width) + "\n"


def write_schema(text: str, path: Path) -> None:
    """Write the schema text to a file, with LF line endings on every platform.

    Args:
        text: The rendered schema.
        path: The file to write; its folder must already exist.
    """
    # Without newline="\n" Windows would write CRLF, and the file would differ between computers.
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    """Export the schema to the frontend folder.

    Returns:
        The exit code: 0 on success.
    """
    text = render_schema(build_schema(), read_print_width(PRETTIER_CONFIG_PATH))
    write_schema(text, OUTPUT_PATH)
    print(f"OpenAPI schema written to {OUTPUT_PATH.relative_to(REPO_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
