"""Tests for the OpenAPI export script, offline, with the app built in memory."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "export_openapi.py"
WIDTH = 40


def load_script() -> ModuleType:
    """Import scripts/export_openapi.py, which is not part of the package."""
    spec = importlib.util.spec_from_file_location("export_openapi", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


exporter = load_script()


def render(value: dict[str, Any], width: int = WIDTH) -> str:
    """Render a schema with the script, at a small width that makes wrapping easy to test."""
    text: str = exporter.render_schema(value, width)
    return text


def test_render_is_deterministic_with_sorted_keys() -> None:
    """Two renders of the same schema are identical, whatever the key order."""
    first = render({"b": 1, "a": {"d": True, "c": None}})
    second = render({"a": {"c": None, "d": True}, "b": 1})

    assert first == second
    assert first == '{\n  "a": {\n    "c": null,\n    "d": true\n  },\n  "b": 1\n}\n'


def test_objects_are_always_expanded() -> None:
    """A non-empty object puts each key on its own line, however short."""
    text = render({"a": {"b": 1}})

    assert text == '{\n  "a": {\n    "b": 1\n  }\n}\n'


def test_empty_containers_stay_on_one_line() -> None:
    """Empty objects and arrays are printed as {} and []."""
    assert render({"a": {}, "b": []}) == '{\n  "a": {},\n  "b": []\n}\n'


def test_short_array_of_plain_values_stays_on_one_line() -> None:
    """An array of scalars that fits in the width is printed on one line."""
    text = render({"a": ["x", 1, True, None]})

    assert text == '{\n  "a": ["x", 1, true, null]\n}\n'


def test_array_that_fits_exactly_stays_on_one_line() -> None:
    """An array ending exactly at the width still stays on one line."""
    # Two spaces, the key and the separator take 7 characters, the array the other 33.
    value = ["a" * 29]
    line = '  "a": ' + json.dumps(value)
    assert len(line) == WIDTH

    assert render({"a": value}) == "{\n" + line + "\n}\n"


def test_trailing_comma_counts_towards_the_width() -> None:
    """A comma after the array can push it past the width."""
    # The same array fits alone but not when a comma follows it.
    text = render({"a": ["a" * 29], "b": 1})

    assert text == '{\n  "a": [\n    "' + "a" * 29 + '"\n  ],\n  "b": 1\n}\n'


def test_long_array_of_strings_puts_one_item_per_line() -> None:
    """A string array too long for one line puts one item per line."""
    text = render({"a": ["first-item", "second-item", "third-item"]})

    assert text == (
        '{\n  "a": [\n    "first-item",\n    "second-item",\n    "third-item"\n  ]\n}\n'
    )


def test_array_holding_objects_is_expanded() -> None:
    """An array holding an object is never printed on one line."""
    text = render({"a": [{"b": 1}]})

    assert text == '{\n  "a": [\n    {\n      "b": 1\n    }\n  ]\n}\n'


def test_array_of_pairs_is_always_broken() -> None:
    """An array of arrays with two or more items each is always broken."""
    text = render({"a": [[1, 2], [3, 4]]})

    assert text == '{\n  "a": [\n    [1, 2],\n    [3, 4]\n  ]\n}\n'


def test_long_number_array_fills_lines_as_prettier_does() -> None:
    """A long number array puts as many numbers on each line as fit."""
    text = render({"a": list(range(100, 120))})

    lines = text.splitlines()
    assert lines[1] == '  "a": ['
    assert lines[2] == "    100, 101, 102, 103, 104, 105, 106,"
    assert lines[3] == "    107, 108, 109, 110, 111, 112, 113,"
    assert lines[4] == "    114, 115, 116, 117, 118, 119"
    assert lines[5] == "  ]"
    assert all(len(line) <= WIDTH for line in lines)


def test_last_number_may_end_exactly_at_the_width() -> None:
    """The last number of a filled array may end exactly at the width."""
    # The last item has no comma after it, so it may reach the width exactly.
    lines = render({"a": [10**9, 10**9, 10**11]}).splitlines()

    assert lines[2] == "    1000000000, 1000000000, 100000000000"
    assert len(lines[2]) == WIDTH


def test_number_followed_by_a_comma_wraps_at_the_width() -> None:
    """A number that only fits without its comma moves to the next line."""
    lines = render({"a": [10**9, 10**9, 10**11, 1]}).splitlines()

    assert lines[2] == "    1000000000, 1000000000,"
    assert lines[3] == "    100000000000, 1"


def test_booleans_are_not_filled_like_numbers() -> None:
    """Booleans are not numbers, so a long boolean array puts one per line."""
    text = render({"a": [True, False, True, False, True, False]})

    assert "    true,\n    false," in text


def test_non_ascii_text_is_escaped() -> None:
    """Non-ASCII characters are escaped, so each one takes one column."""
    assert render({"a": "città"}) == '{\n  "a": "citt\\u00e0"\n}\n'


def test_written_file_has_lf_line_endings(tmp_path: Path) -> None:
    """The written file uses LF line endings, on Windows too."""
    path = tmp_path / "openapi.json"

    exporter.write_schema(render({"a": {"b": [1, 2]}}), path)

    data = path.read_bytes()
    assert b"\r\n" not in data
    assert data.endswith(b"}\n")


def test_print_width_comes_from_the_prettier_config(tmp_path: Path) -> None:
    """The width is read from printWidth in the Prettier configuration."""
    config = tmp_path / ".prettierrc.json"
    config.write_text('{"printWidth": 120}', encoding="utf-8")

    assert exporter.read_print_width(config) == 120


def test_print_width_defaults_without_config(tmp_path: Path) -> None:
    """Without a file or a printWidth key, Prettier's default width is used."""
    missing = tmp_path / ".prettierrc.json"
    unset = tmp_path / "unset.json"
    unset.write_text('{"singleQuote": true}', encoding="utf-8")

    assert exporter.read_print_width(missing) == exporter.PRETTIER_DEFAULT_PRINT_WIDTH
    assert exporter.read_print_width(unset) == exporter.PRETTIER_DEFAULT_PRINT_WIDTH


def test_app_schema_parses_back_to_the_same_dictionary() -> None:
    """The rendered schema of the app is valid JSON equal to the schema."""
    schema: dict[str, Any] = exporter.build_schema()
    width: int = exporter.read_print_width(exporter.PRETTIER_CONFIG_PATH)

    text = render(schema, width)

    assert json.loads(text) == schema
    assert text == render(exporter.build_schema(), width)
