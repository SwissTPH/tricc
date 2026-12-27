"""A constraint naming its own question reads it as ``$this`` (the Global young infant age in days)."""

import pandas as pd

from tricc_oo.converters.xml_to_tricc import parse_expression, self_reference_as_this
from tricc_oo.models.base import TriccOperation, TriccReference


def refs(operation):
    out = []
    for r in operation.reference:
        out += refs(r) if isinstance(r, TriccOperation) else [r]
    return out


def test_own_name_becomes_this_other_names_stay():
    op = self_reference_as_this(
        parse_expression("", '"p_age_days" >= 0 and Coalesce("p_age_weeks", 0) * 7 + "p_age_days" <= 59'),
        "p_age_days",
    )
    flat = refs(op)
    assert flat.count("$this") == 2
    assert [r.value for r in flat if isinstance(r, TriccReference)] == ["p_age_weeks"]


def test_no_name_or_plain_reference():
    ref = TriccReference("x")
    assert self_reference_as_this(ref, None) is ref
    assert self_reference_as_this(TriccReference("x"), "x") == "$this"


def test_yaml_constraint_on_itself_builds(tmp_path):
    import os
    from tricc_oo.runner import run_project_build

    project = tmp_path / "p"
    (project / "activities").mkdir(parents=True)
    (project / "tricc.yaml").write_text(
        "title: Self constraint\ninput_strategy: YamlStrategy\noutput_strategies: [XLSFormStrategy]\n"
        "interventions:\n  - id: main\n    name: main\n    title: Main\n    activity: [activities/age.activity.yaml]\n"
    )
    (project / "activities" / "age.activity.yaml").write_text(
        """id: age
name: age
title: Age
nodes:
  - {id: s, type: start}
  - {id: w, type: integer, name: p_age_weeks, label: Weeks}
  - {id: d, type: integer, name: p_age_days, label: Days,
     constraint: '"p_age_days" >= 0 and Coalesce("p_age_weeks", 0) * 7 + "p_age_days" <= 59'}
  - {id: c, type: calculate, name: age_in_days, label: Age in days,
     calculate: 'Coalesce("p_age_weeks",0)*7 + Coalesce("p_age_days",0)'}
  - {id: e, type: end}
edges:
  - {id: e1, source: s, target: w}
  - {id: e2, source: w, target: d}
  - {id: e3, source: d, target: e}
"""
    )
    out = tmp_path / "out"
    run_project_build(str(project), str(out), cli_output_strategy="XLSFormStrategy")
    (form,) = [os.path.join(r, f) for r, _, fs in os.walk(out) for f in fs if f.endswith(".xlsx")]
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("").set_index("name")
    constraint = survey.loc["p_age_days", "constraint"]
    assert "${p_age_days}" not in constraint and ".>=0" in constraint.replace(" ", "")
