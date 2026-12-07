# Sesame backend

Python 3.11 package `sesame`, managed with [uv](https://docs.astral.sh/uv/).

## Install

From this folder:

```bash
uv sync --all-extras
```

This installs every optional group (speaker, asr, antispoof, prosody, audio, storage, crypto,
experiments) and the dev tools. On Linux and Windows PyTorch comes from the CPU-only index; on
Intel Macs it is limited to 2.2.x, the last release with Intel macOS wheels. `mlx-whisper` is
installed only on Apple Silicon.

## Checks

```bash
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run lint-imports
uv run pytest
```

Tests that need real models or network are marked `model` and skipped by default; run them with
`uv run pytest -m model`.

## Layers

The code follows a hexagonal architecture; dependencies point inwards only.

| Folder | Contents |
| --- | --- |
| `src/sesame/domain/` | Pure rules (models, step-up, fusion, lockout, normalization), standard library only |
| `src/sesame/ports/` | Contracts as `typing.Protocol` classes |
| `src/sesame/adapters/` | One folder per port: real implementations and a deterministic fake |
| `src/sesame/services/` | Use cases: enrollment, verification, admin |
| `src/sesame/api/` | FastAPI app, routers, schemas and dependency wiring |
| `tests/` | Tests, run offline with the fake adapters |
