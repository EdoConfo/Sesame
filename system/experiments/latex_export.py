"""Deterministic LaTeX macro and tabular body export for experiment results."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType


class LatexExportError(ValueError):
    """Raised when macro names, numeric values, or table shapes cannot be exported."""


_VALID_MACRO_RE = re.compile(r"^[a-z][A-Za-z]*$")
_SPLIT_TOKENS_RE = re.compile(r"[_\-\s]+")


def _to_camel_case(name: str) -> str:
    """Convert a macro identifier into a valid LaTeX camelCase command name.

    LaTeX command names may contain ASCII letters only, so underscores, hyphens,
    and spaces are converted into camelCase word boundaries while digits and
    other punctuation are rejected.
    """
    stripped = name.strip()
    if not stripped:
        raise LatexExportError("Macro name must not be empty.")
    tokens = [tok for tok in _SPLIT_TOKENS_RE.split(stripped) if tok]
    if not tokens:
        raise LatexExportError(f"Invalid macro name: {name!r}.")

    first = tokens[0]
    if not first.isascii() or not first.isalpha():
        raise LatexExportError(f"LaTeX macro names must contain ASCII letters only, got {name!r}.")
    parts = [first[0].lower() + first[1:]]
    for token in tokens[1:]:
        if not token.isascii() or not token.isalpha():
            raise LatexExportError(
                f"LaTeX macro names must contain ASCII letters only, got {name!r}."
            )
        parts.append(token[0].upper() + token[1:])

    result = "".join(parts)
    if not _VALID_MACRO_RE.match(result):
        raise LatexExportError(f"Invalid camelCase macro name derived from {name!r}: {result!r}.")
    return result


def _format_value(value: float | str, float_format: str) -> str:
    """Format a scalar macro value and validate it for single-line LaTeX output."""
    if isinstance(value, bool):
        raise LatexExportError(f"Boolean values are not supported, got {value!r}.")
    if isinstance(value, (int, float)):
        numeric = float(value)
        if not math.isfinite(numeric):
            raise LatexExportError(f"Numeric value must be finite, got {value!r}.")
        return format(numeric, float_format)
    if "\n" in value or "\r" in value:
        raise LatexExportError(f"Macro string value must be single-line, got {value!r}.")
    return value


def _format_table_body(name: str, rows: Sequence[Sequence[str]]) -> list[str]:
    """Format a table as a deterministic LaTeX macro wrapping ``tabular`` rows."""
    if not rows:
        raise LatexExportError(f"Table {name!r} must contain at least one row.")
    expected_cols = len(rows[0])
    if expected_cols == 0:
        raise LatexExportError(f"Table {name!r} rows must contain at least one column.")

    lines = [f"\\newcommand{{\\{name}}}{{%"]
    for row_idx, row in enumerate(rows):
        if len(row) != expected_cols:
            raise LatexExportError(
                f"Table {name!r} row {row_idx} has {len(row)} columns, expected {expected_cols}."
            )
        for cell in row:
            if "\n" in cell or "\r" in cell:
                raise LatexExportError(f"Table {name!r} contains a multi-line cell: {cell!r}.")
        joined = " & ".join(row)
        lines.append(f"  {joined} \\\\")
    lines.append("}")
    return lines


def write_results(
    path: Path | str,
    values: Mapping[str, float | str],
    tables: Mapping[str, Sequence[Sequence[str]]] = MappingProxyType({}),
    *,
    float_format: str = ".4f",
) -> Path:
    r"""Write experiment values and table bodies to a deterministic ``.tex`` file.

    Macro names are normalized to camelCase (for example ``eer_ecapa`` or
    ``eerEcapa`` becomes ``\\eerEcapa``) and emitted in deterministic sorted
    order so re-running experiments yields minimal, reproducible diffs.

    Args:
        path: Output ``.tex`` file path (parent directories are created if needed).
        values: Mapping of macro name to numeric or string value.
        tables: Optional mapping of macro name to ``tabular`` row sequences.
        float_format: Python format specifier applied to float values (default ``".4f"``).

    Returns:
        Resolved output ``Path`` written to disk.

    Raises:
        LatexExportError: If macro names are invalid or collide, numbers are
            non-finite, or table rows have inconsistent column counts.
    """
    output_path = Path(path)
    seen_macros: dict[str, str] = {}

    normalized_values: list[tuple[str, str]] = []
    for raw_name, raw_val in values.items():
        macro = _to_camel_case(raw_name)
        if macro in seen_macros:
            raise LatexExportError(
                f"Duplicate macro name {macro!r} from {seen_macros[macro]!r} and {raw_name!r}."
            )
        seen_macros[macro] = raw_name
        normalized_values.append((macro, _format_value(raw_val, float_format)))
    normalized_values.sort(key=lambda item: item[0])

    normalized_tables: list[tuple[str, Sequence[Sequence[str]]]] = []
    for raw_name, rows in tables.items():
        macro = _to_camel_case(raw_name)
        if macro in seen_macros:
            raise LatexExportError(
                f"Duplicate macro name {macro!r} from {seen_macros[macro]!r} and {raw_name!r}."
            )
        seen_macros[macro] = raw_name
        normalized_tables.append((macro, rows))
    normalized_tables.sort(key=lambda item: item[0])

    lines: list[str] = ["% Generated by system/experiments/latex_export.py. Do not edit by hand."]
    for macro, formatted in normalized_values:
        lines.append(f"\\newcommand{{\\{macro}}}{{{formatted}}}")

    for macro, rows in normalized_tables:
        if len(lines) > 1:
            lines.append("")
        lines.extend(_format_table_body(macro, rows))

    content = "\n".join(lines) + "\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path
