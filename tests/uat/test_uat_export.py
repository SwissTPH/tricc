"""UAT on real content: build each project listed in ``TRICC_UAT_DIRS`` and check the export.

Opt-in (needs the content and about a minute per project):

    TRICC_UAT_DIRS=../global-almanach/tests/uat pytest tests/uat/test_uat_export.py

The browser scenarios of the same projects run in ``tests/uat/e2e`` (Playwright).
"""

from __future__ import annotations

import pytest

from tests.uat.build import build_project
from tests.uat.checks import QUESTIONNAIRE_CHECKS, Package, run_checks
from tests.uat.manifest import uat_projects

PROJECTS = uat_projects()
CHECKS = list(QUESTIONNAIRE_CHECKS) + ["plan-target"]

pytestmark = pytest.mark.skipif(not PROJECTS, reason="set TRICC_UAT_DIRS to run the UAT export checks")


@pytest.fixture(scope="module", params=PROJECTS, ids=[p.name for p in PROJECTS])
def package(request):
    project = request.param
    error = build_project(project)
    if error:
        pytest.fail(error)
    return Package.load(project.package_dir)


def test_package_has_questionnaires(package):
    assert package.questionnaires, f"no Questionnaire in {package.root}"


@pytest.mark.parametrize("check", CHECKS)
def test_export_check(package, check):
    findings = run_checks(package, only=[check])
    shown = "\n".join(str(f) for f in findings[:25])
    more = f"\n… and {len(findings) - 25} more" if len(findings) > 25 else ""
    assert not findings, f"{len(findings)} finding(s):\n{shown}{more}"
