"""A calculate on the flow with a constant expression is that constant, reached or not.

fix/20261210-calculate-constant-in-flow.md: Global ALMANACH's Order test block had
``test_ordered`` with ``calculate: "true"`` behind the "needs a test?" rhombus; it was true for
every child (the after-test task always created, the tests-ordered End always reached). The
import warns (``W_CALCULATE_CONSTANT_IN_FLOW``); without an expression the calculate is true
when the flow reaches it (the sequence logic).
"""

from __future__ import annotations

import glob
import logging
import os

import openpyxl
import pytest

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "constant_in_flow")
WARNINGS = []


class _Collect(logging.Handler):
    def emit(self, record):
        if "W_CALCULATE_CONSTANT_IN_FLOW" in record.getMessage():
            WARNINGS.append(record.getMessage())


@pytest.fixture(scope="module")
def calculations(tmp_path_factory):
    out = tmp_path_factory.mktemp("constant_in_flow")
    handler = _Collect(level=logging.WARNING)
    logger = logging.getLogger("default")
    logger.addHandler(handler)
    try:
        assert run_project_build(PROJECT, str(out), cli_output_strategy="XLSFormStrategy") == 0
    finally:
        logger.removeHandler(handler)
    (path,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    sheet = openpyxl.load_workbook(path)["survey"]
    header = [c.value for c in sheet[1]]
    rows = [dict(zip(header, r)) for r in sheet.iter_rows(min_row=2, values_only=True)]
    return {r["name"]: str(r.get("calculation") or "") for r in rows if r.get("type") == "calculate"}


def test_a_constant_on_the_flow_is_a_warning(calculations):
    assert any("'ordered_constant'" in w for w in WARNINGS), WARNINGS
    assert not any("'ordered_reached'" in w for w in WARNINGS), WARNINGS


def test_without_expression_it_follows_the_flow(calculations):
    assert "needs_test" in calculations["ordered_reached"]
    assert "needs_test" not in calculations["ordered_constant"]
