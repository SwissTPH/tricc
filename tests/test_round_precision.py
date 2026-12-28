"""``Round(x, precision)`` keeps its precision in every output (fix/20261227-round-precision.md)."""

import json
import shutil
import subprocess
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from lxml import etree

from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference, TriccStatic
from tricc_oo.strategies.output.dhis2_form import DHIS2Strategy
from tricc_oo.strategies.output.fhir_form import FHIRStrategy
from tricc_oo.strategies.output.openmrs_form import OpenMRSStrategy
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.visitors.constant_eval import evaluate_constant


def _project():
    project = MagicMock()
    project.start_pages = {}
    project.pages = {}
    project.code_systems = {}
    return project


def _bare(cls):
    """A strategy whose writers can be called without a project (OpenMRS and DHIS2 are abstract)."""
    stub = type(f"Bare{cls.__name__}", (cls,), {})
    stub.__abstractmethods__ = frozenset()
    return object.__new__(stub)


def _round(value, precision=None):
    refs = [value if not isinstance(value, (int, float, str)) else TriccStatic(value)]
    if precision is not None:
        refs.append(precision if not isinstance(precision, int) else TriccStatic(precision))
    return TriccOperation(TriccOperator.ROUND, refs)


W = TriccReference("w")
SUM = TriccOperation(TriccOperator.PLUS, [TriccReference("a"), TriccReference("b")])
P = TriccReference("p")


class TestXPath:
    def write(self, operation):
        return XLSFormStrategy(_project(), "/tmp/round").get_tricc_operation_expression(operation)

    @pytest.mark.parametrize("operation, expected", [
        (_round(W), "round(${w})"),
        (_round(W, 0), "round(${w})"),
        (_round(W, 1), "round(${w} * 10) div 10"),
        (_round(W, 2), "round(${w} * 100) div 100"),
        (_round(W, -1), "round(${w} * 0.1) div 0.1"),
        (_round(SUM, 2), "round((${a}+${b}) * 100) div 100"),
        (_round(W, P), "round(${w} * pow(10, ${p})) div pow(10, ${p})"),
    ])
    def test_text(self, operation, expected):
        assert self.write(operation).replace(" + ", "+") == expected


class TestOpenMRS:
    def write(self, *refs):
        refs = list(refs)
        exprs = [r if isinstance(r, str) else str(r.value) for r in refs]
        return _bare(OpenMRSStrategy).tricc_operation_round(exprs, refs)

    def test_text(self):
        assert self.write("x") == "Math.round(x)"
        assert self.write("x", TriccStatic(0)) == "Math.round(x)"
        assert self.write("x", TriccStatic(2)) == "Math.round(x * 100) / 100"
        assert self.write("x", "p") == "Math.round(x * Math.pow(10, p)) / Math.pow(10, p)"


class TestDHIS2:
    def write(self, *refs):
        refs = list(refs)
        exprs = [r if isinstance(r, str) else str(r.value) for r in refs]
        return _bare(DHIS2Strategy).tricc_operation_round(exprs, refs)

    def test_text(self):
        assert self.write("#{w}") == "d2:round(#{w})"
        assert self.write("#{w}", TriccStatic(1)) == "d2:round(#{w} * 10) / 10"

    def test_a_computed_precision_is_a_power(self):
        assert self.write("#{w}", "#{p}") == "d2:round(#{w} * (10 ^ #{p})) / (10 ^ #{p})"


class TestFHIR:
    def setup_method(self):
        self.strategy = FHIRStrategy(_project(), "/tmp/round")

    def test_cql_passes_the_precision(self):
        assert self.strategy.tricc_operation_round(["w"], [W]) == "Round(w)"
        assert self.strategy.tricc_operation_round(["w", "1.0"], [W, TriccStatic(1)]) == "Round(w, 1)"
        assert self.strategy.tricc_operation_round(["w", "p"], [W, P]) == "Round(w, p)"

    def test_fhirpath_passes_the_precision(self):
        plain = self.strategy.convert_expression_to_fhirpath(_round(W))
        precise = self.strategy.convert_expression_to_fhirpath(_round(W, 1))
        assert plain.endswith(".select($this.round())")
        assert precise.endswith(".select($this.round(1))")
        assert precise.replace(".round(1)", ".round()") == plain


# Values whose decimal halves are exact in binary, so XPath / JavaScript doubles agree with
# the decimal folding (binary drift at other halves is out of scope, see the spec).
CASES = [
    ("2.345", 1), ("2.25", 1), ("-1.25", 1), ("40.2", None), ("-1.5", None),
    ("2.5", None), ("0.125", 2), ("1234.5678", 0), ("7.0625", 3),
]


def _folded(number, precision):
    return Decimal(str(evaluate_constant(_round(TriccStatic(Decimal(number)), precision)).value))


@pytest.mark.parametrize("number, precision", CASES)
def test_xpath_runtime_equals_the_folded_value(number, precision):
    expression = XLSFormStrategy(_project(), "/tmp/round").get_tricc_operation_expression(
        _round(TriccReference("w"), precision)
    ).replace("${w}", number)
    runtime = etree.XPath(expression)(etree.fromstring("<a/>"))
    assert Decimal(str(runtime)) == _folded(number, precision)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_openmrs_runtime_equals_the_folded_value():
    expressions = [
        _bare(OpenMRSStrategy).tricc_operation_round(
            [number] + ([] if precision is None else [str(precision)]),
            [TriccStatic(Decimal(number))] + ([] if precision is None else [TriccStatic(precision)]),
        )
        for number, precision in CASES
    ]
    script = f"console.log(JSON.stringify([{', '.join(expressions)}]))"
    runtime = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    for (number, precision), value in zip(CASES, runtime):
        assert Decimal(str(value)) == _folded(number, precision), (number, precision)
