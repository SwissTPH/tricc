"""OpenMRS output builds: constants defined, class concrete (issue #129, fix/openmrs-undefined-constants)."""

import glob
import json
import os
import subprocess
import sys
import tempfile
import uuid

import pytest

from tricc_oo.strategies.output import openmrs_form
from tricc_oo.strategies.output.openmrs_form import OpenMRSStrategy

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(REPO, "tests", "data", "yaml")


def test_openmrs_module_has_no_undefined_names():
    pyflakes_api = pytest.importorskip("pyflakes.api")
    pyflakes_reporter = pytest.importorskip("pyflakes.reporter")

    class Collect(pyflakes_reporter.Reporter):
        def __init__(self):
            self.messages = []

        def flake(self, message):
            if type(message).__name__ == "UndefinedName":
                self.messages.append(str(message))

    collect = Collect()
    pyflakes_api.checkPath(openmrs_form.__file__, collect)
    assert collect.messages == []


def test_openmrs_constants():
    # the values removed by ceb31d7: keeps the UUIDs of forms built before May 2026
    assert openmrs_form.UUID_NAMESPACE == uuid.UUID("12345678-1234-5678-9abc-def012345678")
    assert openmrs_form.CIEL_YES == "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    assert openmrs_form.CIEL_NO == "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def test_openmrs_is_instantiable():
    assert not getattr(OpenMRSStrategy, "__abstractmethods__", None)


# edge_labels.yaml has nodes without a label (end, activity end, exclusive): they used to
# crash generate_question on None.replace
@pytest.mark.parametrize("fixture", ["minimal_decision.yaml", "edge_labels.yaml"])
def test_build_openmrs_yes_no(fixture):
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [
                sys.executable, "tests/build.py", "-i", os.path.join(FIXTURES, fixture), "-o", out,
                "-I", "YamlStrategy", "-O", "OpenMRSStrategy",
            ],
            cwd=REPO,
            check=True,
            capture_output=True,
        )
        # the form; configuration/ampathforms holds a copy for Initializer (#146)
        forms = glob.glob(os.path.join(out, "*.json"))
        assert len(forms) == 1
        with open(forms[0], encoding="utf-8") as file:
            text = file.read()
        form = json.loads(text)
        assert "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" in text
        labels = [
            question.get("label")
            for page in form["pages"]
            for section in page["sections"]
            for question in section["questions"]
        ]
        assert None not in labels
