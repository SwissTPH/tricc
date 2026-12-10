"""CQL / FHIRPath: an ``or`` inside an ``and`` keeps its brackets.

fix/20261209-fhir-and-or-brackets.md: both languages bind ``and`` tighter than ``or``. The writers
joined the operands as they came, so a node reached after ``"CHE.B7.DE01" is true`` and a rhombus
on age (both branches) got ``DE01 = true and age < 12 or age >= 12``: shown to every child of
12 months or more (Global ALMANACH registration, "Continue to assess the sick child").
"""

import os

from tests.helpers import load_yaml_project
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.strategies.output.fhir_form import FHIRStrategy

FIXTURE = os.path.join(os.path.dirname(__file__), "data", "yaml", "content_version.yaml")


def _fhir():
    return FHIRStrategy(load_yaml_project(FIXTURE), "/tmp/and_or_out")


def test_or_operand_is_bracketed():
    assert _fhir().bracket_or_operands(["a = true", "b < 12 or b >= 12"]) == ["a = true", "(b < 12 or b >= 12)"]


def test_or_already_bracketed_or_quoted_is_left_alone():
    operands = ["(c or d)", "x = 'a or b'", "f(a or b)"]
    assert _fhir().bracket_or_operands(operands) == operands


def test_the_or_operators_are_the_strategy_language():
    from tricc_oo.strategies.output.html_form import HTMLStrategy

    # HTMLStrategy has no validate() (abstract): a subclass supplies it for the test
    runnable = type("RunnableHTML", (HTMLStrategy,), {"validate": lambda self: True})
    html = runnable.__new__(runnable)
    assert html.bracket_or_operands(["a", "b || c", "d or e"]) == ["a", "(b || c)", "d or e"]
    assert html.tricc_operation_and(["a", "b || c"]) == "a && (b || c)"


def test_writers_keep_the_or_together():
    strategy = FHIRStrategy(load_yaml_project(FIXTURE), "/tmp/and_or_out")
    for write in (strategy.tricc_operation_and, strategy.tricc_operation_fhirpath_and):
        assert write(["a = true", "b < 12 or b >= 12"]) == "a = true and (b < 12 or b >= 12)"


def test_cql_of_an_and_over_an_or():
    strategy = FHIRStrategy(load_yaml_project(FIXTURE), "/tmp/and_or_out")
    operation = transform_cql_to_operation('"a" is true and ("b" < 12 or "b" >= 12)', "test")
    cql = strategy.convert_expression_to_cql(operation)
    assert " and (" in cql and cql.rstrip().endswith(")"), cql
