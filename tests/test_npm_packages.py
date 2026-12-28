"""The npm packages published from this repository: @tricc/lang (tricc_oo/lang/) and @tricc/test-data (tests/).

The capability packages (capabilities/<id>/) are checked in test_output_capabilities.py. The version
bump on a change is checked in CI by scripts/check-npm-packages.mjs (it needs git history).
"""

import fnmatch
import json
import os

import pytest

from tricc_oo.converters.capabilities import SCHEMA_FILE
from tricc_oo.converters.lang import LANG_DIR, lang_version

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")


def _package(folder):
    with open(os.path.join(folder, "package.json"), encoding="utf-8") as file:
        return json.load(file)


def _matches(folder, entry):
    """The files of ``folder`` that a ``files`` entry of package.json selects (a path, a folder or a glob)."""
    path = os.path.join(folder, entry.rstrip("/"))
    if os.path.isdir(path):
        return [os.path.join(dp, f) for dp, _, fs in os.walk(path) for f in fs]
    if any(c in entry for c in "*?["):
        directory, pattern = os.path.split(path)
        return [os.path.join(directory, f) for f in os.listdir(directory) if fnmatch.fnmatch(f, pattern)]
    return [path] if os.path.isfile(path) else []


@pytest.mark.parametrize("folder", [LANG_DIR, TESTS], ids=["lang", "test-data"])
def test_package_manifest(folder):
    pkg = _package(folder)
    assert pkg["name"].startswith("@tricc/")
    assert pkg["license"] == "MPL-2.0"
    assert pkg["publishConfig"] == {"access": "public"}
    assert pkg["repository"]["directory"] == os.path.relpath(folder, ROOT).replace(os.sep, "/")
    assert not pkg.get("dependencies") and not pkg.get("scripts")
    for entry in pkg["files"]:
        assert _matches(folder, entry), f"{pkg['name']}: files entry {entry!r} selects nothing"


def test_lang_package_version_is_the_folder_version():
    assert _package(LANG_DIR)["version"] == lang_version()


def test_lang_package_ships_every_data_file():
    """Every data file; the Python modules of the folder (the function registry and its generator,
    feature/20261226-function-registry.md) are code of tricc_oo, not package data."""
    shipped = {
        os.path.relpath(p, LANG_DIR).replace(os.sep, "/")
        for entry in _package(LANG_DIR)["files"]
        for p in _matches(LANG_DIR, entry)
    }
    on_disk = {
        os.path.relpath(os.path.join(dp, f), LANG_DIR).replace(os.sep, "/")
        for dp, _, fs in os.walk(LANG_DIR)
        for f in fs
        if "__pycache__" not in dp and not f.endswith(".py")
    }
    assert on_disk - shipped == {"package.json"}


def test_capability_schema_is_in_the_lang_package():
    assert os.path.dirname(SCHEMA_FILE) == LANG_DIR
    assert "statement.schema.json" in _package(LANG_DIR)["files"]


def test_wheel_leaves_out_the_npm_manifest():
    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as file:
        text = file.read()
    assert '[tool.setuptools.exclude-package-data]\n"tricc_oo.lang" = ["package.json"]' in text
