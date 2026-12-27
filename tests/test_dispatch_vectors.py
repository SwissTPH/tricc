"""The shared dispatch resolution vectors (feature/20261224-dmn-dispatch.md §2.2, contract C1, C8).

``tests/data/dispatch_vectors.json`` is the reference: every case runs through the real resolution code
(``decode_table`` then ``resolve_entry``; the numbering through ``custom_process_numbers`` and
``number_entries``). tricc-frontend copies the file unchanged and must pass every case.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from tricc_oo.converters.segments import TriccSegmentError, number_entries, resolve_entry
from tricc_oo.converters.static_functions import StaticContext
from tricc_oo.models.decision_table import DecisionTableError, decode_table
from tricc_oo.models.project_config import TriccInterventionConfig
from tricc_oo.visitors.utils import TriccProcessError, custom_process_numbers

VECTORS = os.path.join(os.path.dirname(__file__), "data", "dispatch_vectors.json")
with open(VECTORS, encoding="utf-8") as _handle:
    DATA = json.load(_handle)


def _context(output, features):
    statement = SimpleNamespace(features=set(features), retrieval_contexts=set(), populate_contexts=set())
    return StaticContext(strategy=output, key=output, statement=statement, options={})


def resolve(case):
    try:
        table = decode_table(case["table"], f"tables/{case['table']['id']}.yaml")
        result = resolve_entry(
            table, case["entry_inputs"], _context(case["output"], case["statement_features"]),
            "runtime_segment_dispatch" in case["statement_features"], case["name"],
        )
    except (DecisionTableError, TriccSegmentError) as exc:
        return {"kind": "error", "code": exc.code}
    return result.expected()


@pytest.mark.parametrize("case", DATA["cases"], ids=[c["name"] for c in DATA["cases"]])
def test_dispatch_vector(case):
    assert resolve(case) == case["expected"]


@pytest.mark.parametrize("case", DATA["numbering"], ids=[c["name"] for c in DATA["numbering"]])
def test_numbering_vector(case):
    try:
        custom = custom_process_numbers(case["processes"])
        intervention = TriccInterventionConfig(id="v", title="v", segments=case["entries"])
        got = {"expected_numbers": [n.number for n in number_entries(intervention, {}, {}, custom)]}
    except (TriccProcessError, TriccSegmentError) as exc:
        got = {"expected_error": exc.code}
    assert got == {k: v for k, v in case.items() if k.startswith("expected")}


def test_the_vectors_cover_the_contract_list():
    kinds = {c["expected"]["kind"] for c in DATA["cases"]}
    assert kinds == {"static", "onoff", "switch", "inline", "error"}
    codes = {c["expected"].get("code") for c in DATA["cases"]}
    assert {"E_DISPATCH_INPUT_UNBOUND", "E_DISPATCH_NO_MATCH", "E_DISPATCH_HIT_POLICY", "E_CALL_ARG_UNKNOWN"} <= codes
    switch_outputs = {c["output"] for c in DATA["cases"] if c["expected"]["kind"] in ("switch", "inline")}
    assert {"fhir", "cht"} <= switch_outputs
    assert any(not c["table"]["inputs"] for c in DATA["cases"])
    errors = {c.get("expected_error") for c in DATA["numbering"]}
    assert {"E_SEGMENT_PROCESS", "E_SEGMENT_PROCESS_FULL"} <= errors
    assert any(e["process"] == "main" for c in DATA["numbering"] for e in c["entries"])
    assert any(p.get("after") for c in DATA["numbering"] for p in c["processes"])
    assert any(p and not p.get("after") for c in DATA["numbering"] for p in c["processes"])
