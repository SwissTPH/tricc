"""OpenSRP CQL translates: populate reads and select tests are typed.

fix/20261207-cql-typed-populate-reads.md: a raw ``Observation.value[x]`` in logic, ``'a' in`` a
select_one, ``not a < 12`` and ``Coalesce`` of more than 5 arguments made cql-to-elm reject the
Helper, and every library including it (the BKM app opened the Global ALMANACH forms blank).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from tricc_oo.converters.fhir.populate_helper import populate_logic_type, resolve_populate_reference
from tricc_oo.converters.fhir.repeat_helper import cql_helper_repeat_block
from tricc_oo.models.base import TriccOperation, TriccOperator, TriccStatic
from tricc_oo.models.calculate import TriccNodePopulate
from tricc_oo.models.tricc import TriccNodeSelectMultiple, TriccNodeSelectOne
from tricc_oo.strategies.output.fhir_form import FHIR_VERSION, FHIRStrategy


@pytest.fixture
def strategy():
    project = MagicMock()
    project.start_pages = {}
    project.pages = {}
    project.code_systems = {}
    strategy = FHIRStrategy(project, "/tmp/fhir_typed_reads_out")
    strategy.questionnaires["main"] = {"resourceType": "Questionnaire", "item": []}
    return strategy


def _populate(name, **kwargs):
    return TriccNodePopulate(id=name, name=name, label=name, context=kwargs.pop("context", "encounter"), **kwargs)


def _cql(strategy, operator, *operands):
    return strategy.convert_expression_to_cql(TriccOperation(operator, list(operands)))


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"data_type": "boolean"}, "boolean"),
        ({"concept_type": "Condition"}, "boolean"),
        ({"option_codes": {"Mild": "mild"}}, "string"),
        ({"data_type": "quantity"}, "decimal"),
        ({"data_type": "integer"}, "integer"),
        ({}, None),
    ],
)
def test_the_logic_type_of_a_populate(kwargs, expected):
    assert populate_logic_type(_populate("x", **kwargs)) == expected


def test_a_populate_read_in_logic_is_typed(strategy):
    # a diagnosis read compared with `is true`: a Boolean, not the raw Observation value
    expr = _cql(strategy, TriccOperator.ISTRUE, _populate("very_severe", concept_type="Condition"))
    assert expr == '(Helper."@very_severe" is true)'
    assert strategy._helper_defines["@very_severe"] == (
        "ValueAsBoolean(GetEncounterObservationValue('very_severe', null, null))"
    )
    # a select read: its option code
    _cql(strategy, TriccOperator.EQUAL, _populate("tt", option_codes={"Done": "done"}), TriccStatic("done"))
    assert strategy._helper_defines["@tt"].startswith("ValueAsString(GetEncounterObservationValue('tt'")


def test_select_one_is_compared_select_multiple_is_a_list(strategy):
    one = TriccNodeSelectOne(id="cough", name="cough", label="Cough", list_name="cough")
    assert _cql(strategy, TriccOperator.SELECTED, one, TriccStatic("dry")) == (
        "(Helper.ValueAsString(Helper.GetObservationValue('cough')) = 'dry')"
    )
    many = TriccNodeSelectMultiple(id="signs", name="signs", label="Signs", list_name="signs")
    assert _cql(strategy, TriccOperator.SELECTED, many, TriccStatic("rash")) == (
        "('rash' in Helper.GetEncounterObservationCodes('signs'))"
    )


def test_select_multiple_populate_reads(strategy):
    strategy._select_multiple_concepts.add("signs")
    encounter = _populate("signs")
    assert resolve_populate_reference(encounter, multiple=True) == "GetEncounterObservationCodes('signs')"
    assert _cql(strategy, TriccOperator.SELECTED, encounter, TriccStatic("rash")) == (
        "('rash' in Helper.\"@signs.codes\")"
    )
    history = _populate("signs", context="history", period="P1Y")
    assert _cql(strategy, TriccOperator.SELECTED, history, TriccStatic("rash")) == (
        "('rash' in Split(Helper.\"@signs@P1Y.codes\", ' '))"
    )
    assert "define function GetEncounterObservationCodes(code String):" in cql_helper_repeat_block(FHIR_VERSION)


def test_not_wraps_its_operand(strategy):
    assert strategy.tricc_operation_not(["a < 12"]) == "not (a < 12)"


def test_coalesce_keeps_each_operand_once_and_lists_more_than_five(strategy):
    assert strategy.tricc_operation_coalesce(["a", "b", "a"]) == "Coalesce(a, b)"
    assert strategy.tricc_operation_coalesce(["a", "a"]) == "a"
    assert strategy.tricc_operation_coalesce(list("abcdef")) == "Coalesce({a, b, c, d, e, f})"
