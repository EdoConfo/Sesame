"""Smoke tests for the package scaffold."""

import importlib

import pytest

LAYERS: tuple[str, ...] = ("domain", "ports", "adapters", "services", "api")


def test_package_imports() -> None:
    """The top-level package can be imported."""
    module = importlib.import_module("sesame")
    assert module.__doc__


@pytest.mark.parametrize("layer", LAYERS)
def test_layer_packages_exist(layer: str) -> None:
    """Every architecture layer is an importable subpackage."""
    module = importlib.import_module(f"sesame.{layer}")
    assert module.__name__ == f"sesame.{layer}"
