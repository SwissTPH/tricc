"""An activity called after a merge keeps the gate of the activity that calls it.

Fixture ``tests/data/activity_gate_display_bridge.drawio``: Main calls Signs when
``danger = 0``. On Signs, the "Fever?" rhombus is reached from the Cough goto and from
the "Cough?" rhombus, so TRICC puts a display bridge before it; "Fever?" calls the Fever
page. The Fever gate must hold ``danger = 0`` as well as ``fever``.

See fix/20261209-activity-gate-display-bridge.md.
"""

import glob

import pandas as pd
import pytest

from tricc_oo.cli import main as cli_main

FIXTURE = "tests/data/activity_gate_display_bridge.drawio"


def _gates(tmp_path, output):
    out = tmp_path / "out"
    assert cli_main(["-i", FIXTURE, "-o", str(out), "-O", output]) == 0
    (form,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    return {
        row["name"]: row["calculation"]
        for _, row in survey.iterrows()
        if row["name"].startswith("gcalc_")
    }


def _gate(gates, page):
    (name,) = [n for n in gates if f"_gate_{page}_page" in n]
    return gates[name]


@pytest.mark.parametrize("output", ["XLSFormStrategy", "XLSFormCHTStrategy"])
def test_activity_after_a_display_bridge_keeps_the_caller_gate(tmp_path, output):
    gates = _gates(tmp_path, output)
    assert "${danger}" in _gate(gates, "signs")
    fever = _gate(gates, "fever")
    # before the fix: number(${fever}>=1), shown with a danger sign
    assert "${fever}" in fever
    assert "coalesce(${danger},'')=0" in fever


@pytest.mark.parametrize("output", ["XLSFormStrategy"])
def test_activity_after_a_plain_path_is_unchanged(tmp_path, output):
    gates = _gates(tmp_path, output)
    assert _gate(gates, "cough") == "number(coalesce(${danger},'')=0 and coalesce(${cough},-2147483648)>0)"
