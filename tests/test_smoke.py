"""Phase 0 smoke tests: the package imports and the CLI reports its version."""

from __future__ import annotations

import importlib
import subprocess
import sys

import pytest

import open_sysrev
from open_sysrev.cli import main

SUBPACKAGES = [
    "protocol",
    "search",
    "screening",
    "fulltext",
    "extraction",
    "appraisal",
    "synthesis",
    "reporting",
    "llm",
    "audit",
]


def test_version_is_a_string() -> None:
    assert isinstance(open_sysrev.__version__, str)
    assert open_sysrev.__version__


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackages_import(name: str) -> None:
    module = importlib.import_module(f"open_sysrev.{name}")
    assert module.__doc__


def test_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert open_sysrev.__version__ in capsys.readouterr().out


def test_cli_without_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "pre-alpha" in capsys.readouterr().out


def test_module_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "open_sysrev", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.startswith("sysrev ")
