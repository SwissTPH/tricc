"""Segments and dispatch as the Global ALMANACH project writes them (feature/20261224-dmn-dispatch.md §2).

``tests/data/projects/segments_global``: the registration is a dispatch on ``OutputStrategy()`` and
``HasCapability('patient')`` (reg-record for CHT and FHIR, reg-plain for XLSForm, reg-opensrp for OpenSRP);
``infant`` lists no ``activity:``; ``shared`` is reached from the kept segment ``symptoms`` and from the
left-out target ``reg-opensrp``; expressions are written as the editor writes them, ``{intent, expression}``;
``classify`` is entered through its diagnosis; ``feed`` is a drawn ``start`` page with a run-time
applicability. ``tests/data/projects/segment_root_unconnected``: a segment page whose start has no edge.
``tests/data/projects/segment_root_dangling``: the same, entered through a decision with no incoming edge.
"""

from __future__ import annotations

import glob
import json
import logging
import os

import pandas as pd
import pytest

from tricc_oo.runner import run_project_build
from tricc_oo.strategies.input.yaml import expression_text

DATA = os.path.join(os.path.dirname(__file__), "data", "projects")
PROJECT = os.path.join(DATA, "segments_global")
UNCONNECTED = os.path.join(DATA, "segment_root_unconnected")
DANGLING = os.path.join(DATA, "segment_root_dangling")
STRATEGIES = ("XLSFormStrategy", "XLSFormCHTStrategy", "FHIRStrategy")


class _Collect(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("segments_global")
    collect = _Collect()
    logger = logging.getLogger("default")
    logger.addHandler(collect)
    try:
        codes = {s: run_project_build(PROJECT, str(out), cli_output_strategy=s) for s in STRATEGIES}
    finally:
        logger.removeHandler(collect)
    return out, codes, collect.messages


def survey(out, strategy, intervention):
    (form,) = glob.glob(os.path.join(str(out), strategy, intervention, "*.xlsx"))
    return pd.read_excel(form, sheet_name="survey", dtype=str).fillna("").set_index("name")


def fhir_text(out, intervention):
    files = glob.glob(os.path.join(str(out), "FHIRStrategy", intervention, "**", "*.json"), recursive=True)
    return "".join(open(p, encoding="utf-8").read() for p in files)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_builds(built, strategy):
    _, codes, _ = built
    assert codes[strategy] == 0


def test_dispatch_target_not_in_the_activity_list_is_read(built):
    # infant lists no activity: reg-record (CHT, FHIR) and reg-plain (XLSForm) are found by id, and the
    # chosen target's activity, rejected before for its {intent, expression} calculate, is built
    out, _, _ = built
    cht = survey(out, "XLSFormCHTStrategy", "infant")
    assert "is_infant" in cht.index and "plain_name" not in cht.index
    assert "age_days" in cht.loc["is_infant", "calculation"] and "<60" in cht.loc["is_infant", "calculation"]
    assert "plain_name" in survey(out, "XLSFormStrategy", "infant").index
    text = fhir_text(out, "infant")
    assert "age_days" in text and "plain_name" not in text


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_activity_reached_from_a_kept_segment_and_a_left_out_target_is_built(built, strategy):
    out, _, _ = built
    for intervention in ("child", "infant"):
        if strategy == "FHIRStrategy":
            assert "shared_note" in fhir_text(out, intervention)
        else:
            assert "shared_note" in survey(out, strategy, intervention).index


def test_editor_expressions_read_as_their_cql(built):
    out, _, _ = built
    df = survey(out, "XLSFormStrategy", "child")
    assert "cough_yes" in df.loc["cough_days", "relevance"]
    assert "365" in df.loc["cough_days", "constraint"]
    (form,) = glob.glob(os.path.join(str(out), "XLSFormStrategy", "child", "*.xlsx"))
    choices = pd.read_excel(form, sheet_name="choices", dtype=str).fillna("").set_index("value")
    assert choices.loc["cough_long", "choice_filter"] and not choices.loc["cough_yes", "choice_filter"]
    assert "intent" not in json.dumps(df.to_dict())


def test_drawn_start_page_as_a_segment_keeps_its_applicability(built):
    out, _, _ = built
    df = survey(out, "XLSFormStrategy", "child")
    assert "feed_note" in df.index and "comment" in df.index
    groups = df[df["type"] == "begin group"]
    feed = [r for name, r in groups.iterrows() if name.startswith("feed")]
    assert feed and "cough_no" in feed[0]["relevance"]


def test_page_entered_through_its_diagnosis_is_built(built):
    out, _, _ = built
    assert "cough_advice" in survey(out, "XLSFormStrategy", "child").index


def test_segment_dispatch_table_is_not_reported_unused(built):
    _, _, messages = built
    assert not [m for m in messages if "'patient_registration' is not called" in m]


def test_segment_page_whose_start_has_no_edge_is_reported(tmp_path):
    logging.disable(logging.CRITICAL)
    try:
        with pytest.raises(ValueError, match=r"E_PAGE_ROOT_UNCONNECTED: page 'feed' \(Feeding\): its root 'fd_start'"):
            run_project_build(UNCONNECTED, str(tmp_path), cli_output_strategy="XLSFormStrategy")
    finally:
        logging.disable(logging.NOTSET)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_segment_page_entered_through_a_dangling_decision_is_built(tmp_path, strategy):
    # the decision's injected path (a bridge) is a dangling calculate of the page and of its segment instance
    run_project_build(DANGLING, str(tmp_path), cli_output_strategy=strategy)
    if strategy == "XLSFormStrategy":
        rows = survey(str(tmp_path), strategy, "child")
        assert "age_months" in rows.loc["breastfeed", "relevance"]


@pytest.mark.parametrize(
    "value, expected",
    [
        ('"a" > 1', '"a" > 1'),
        ({"intent": "When a is big", "expression": '"a" > 1'}, '"a" > 1'),
        ({"expression": '"a" > 1'}, '"a" > 1'),
        ({"intent": "not written yet"}, None),
        ({"intent": "blank", "expression": "  "}, None),
        ({"other": 1}, {"other": 1}),
        (None, None),
    ],
)
def test_expression_text(value, expected):
    assert expression_text(value, "here") == expected
