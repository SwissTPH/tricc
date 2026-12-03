"""DHIS2Strategy is selectable by name; SpiceStrategy is gone (issue #117, fix/drop-spice-register-dhis2)."""

import glob
import importlib
import json
import os
import subprocess
import sys
import tempfile

import pytest

import tricc_oo.strategies  # noqa: F401  (registers the built-in strategies)
from tricc_oo.strategies.output.dhis2_form import DHIS2Strategy
from tricc_oo.strategies.registry import get_output_strategy, list_output_strategies

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "basic_flow_with_calc.yaml")


def test_dhis2_is_registered():
    assert get_output_strategy("DHIS2Strategy") is DHIS2Strategy
    assert "DHIS2Strategy" in list_output_strategies()


def test_dhis2_is_instantiable():
    assert not getattr(DHIS2Strategy, "__abstractmethods__", None)


def test_spice_is_removed():
    assert "SpiceStrategy" not in list_output_strategies()
    with pytest.raises(ImportError):
        importlib.import_module("tricc_oo.strategies.output.spice")
    assert not os.path.exists(os.path.join(REPO, "capabilities", "spice"))


def test_build_dhis2_by_name():
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy", "-O", "DHIS2Strategy"],
            cwd=REPO,
            check=True,
            capture_output=True,
        )
        metadata = glob.glob(os.path.join(out, "**", "*_metadata.json"), recursive=True)
        assert len(metadata) == 1
        with open(metadata[0], encoding="utf-8") as file:
            assert "programs" in json.load(file)


class _Project:
    def intervention_name(self):
        return "demo"


def _bare_strategy(output_path):
    strategy = DHIS2Strategy.__new__(DHIS2Strategy)
    strategy.project = _Project()
    strategy.output_path = output_path
    return strategy


def test_validate_checks_metadata_file():
    with tempfile.TemporaryDirectory() as out:
        strategy = _bare_strategy(out)
        assert strategy.validate() is False  # no file
        os.makedirs(os.path.join(out, "demo"))
        path = os.path.join(out, "demo", "demo_metadata.json")
        with open(path, "w", encoding="utf-8") as file:
            file.write("{not json")
        assert strategy.validate() is False
        with open(path, "w", encoding="utf-8") as file:
            json.dump({"programs": []}, file)
        assert strategy.validate() is False
        with open(path, "w", encoding="utf-8") as file:
            json.dump({"programs": [{"id": "A2Z6W805Sz5"}]}, file)
        assert strategy.validate() is True
