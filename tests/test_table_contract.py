"""Decision table calls are part of the output strategy contract.

fix/20261209-fhir-decision-table-contained-lookup.md: the lookup syntax lives in the strategies,
not in the shared serializer (``serializers/dmn_instance`` builds the predicate's tests with
callbacks). ``BaseOutPutStrategy`` declares the contract abstract, so a new strategy has to
implement it or declare ``InlineDecisionTables`` (it writes every table inline).
"""

import pytest

from tricc_oo.models.decision_table import DecisionTable, TableColumn
from tricc_oo.serializers.dmn_instance import table_tests
from tricc_oo.strategies.output.base_output_strategy import BaseOutPutStrategy, InlineDecisionTables
from tricc_oo.strategies.output.dhis2_form import DHIS2Strategy
from tricc_oo.strategies.output.fhir_form import FHIRStrategy
from tricc_oo.strategies.output.openmrs_form import OpenMRSStrategy
from tricc_oo.strategies.output.xls_form import XLSFormStrategy

TABLE_METHODS = ("table_call_expression", "table_item_column", "table_empty_test", "table_not_empty_test")
LOGIC_METHODS = ("logic_or_operators", "number_truth")

WEIGHT = DecisionTable(
    id="w",
    inputs=[TableColumn(name="weight", type="decimal")],
    outputs=[TableColumn(name="dose", type="decimal")],
    rules=[["[3..6)", "0.4"], ["[6..10)", "0.75"]],
)


def test_the_table_contract_is_abstract():
    assert set(TABLE_METHODS) <= BaseOutPutStrategy.__abstractmethods__


def test_the_logic_contract_is_abstract():
    """fix/20261209-fhir-and-or-brackets.md, fix/20261209-fhir-is-true-on-number.md."""
    assert set(LOGIC_METHODS) <= BaseOutPutStrategy.__abstractmethods__


@pytest.mark.parametrize(
    "strategy, ors, true, false",
    [
        (XLSFormStrategy, (" or ",), ">=1", "=0"),
        (FHIRStrategy, (" or ", " xor ", " implies "), ">= 1", "= 0"),
        (DHIS2Strategy, ("||",), ">= 1", "== 0"),
        (OpenMRSStrategy, ("||",), ">= 1", "=== 0"),
    ],
)
def test_each_strategy_writes_the_logic_in_its_language(strategy, ors, true, false):
    s = strategy.__new__(strategy)
    assert s.logic_or_operators() == ors
    assert (s.number_truth(True), s.number_truth(False)) == (true, false)


def test_a_strategy_without_the_contract_cannot_be_built():
    names = BaseOutPutStrategy.__abstractmethods__ - set(TABLE_METHODS)
    incomplete = type("Incomplete", (BaseOutPutStrategy,), {name: lambda self, *a, **k: None for name in names})
    with pytest.raises(TypeError, match="table_"):
        incomplete(None, "/tmp/contract")


@pytest.mark.parametrize("strategy", [DHIS2Strategy, OpenMRSStrategy])
def test_inline_strategies_refuse_a_kept_call(strategy):
    assert issubclass(strategy, InlineDecisionTables)
    with pytest.raises(NotImplementedError, match="inline"):
        strategy.__new__(strategy).table_item_column("o0")


def test_each_strategy_writes_the_same_tests_in_its_language():
    arguments = [("A", "N", None)]
    xpath = table_tests(WEIGHT, "first", arguments, XLSFormStrategy.__new__(XLSFormStrategy))
    fhirpath = table_tests(WEIGHT, "first", arguments, FHIRStrategy.__new__(FHIRStrategy))
    assert xpath == ["(A!='' and (N>=i0_lo) and (N<i0_hi))"]
    assert fhirpath == [
        "((A).exists() and (N>=part.where(name='i0_lo').value) and (N<part.where(name='i0_hi').value))"
    ]
