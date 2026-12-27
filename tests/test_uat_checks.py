"""Unit tests for the UAT export checks (tests/uat/checks.py) on small hand-written packages."""

import unittest

from tests.uat.checks import Package, run_checks

HIDDEN = {"url": "http://hl7.org/fhir/StructureDefinition/questionnaire-hidden", "valueBoolean": True}


def _expr(kind, expression, language="text/fhirpath"):
    return {
        "url": f"http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-{kind}",
        "valueExpression": {"language": language, "expression": expression},
    }


def _package(*questionnaires, cql=None):
    pkg = Package(root="")
    for q in questionnaires:
        pkg.questionnaires[q["name"]] = q
    pkg.cql = cql or {}
    return pkg


def _checks(pkg, check):
    return [f for f in run_checks(pkg, only=[check])]


class TestItemPath(unittest.TestCase):
    def setUp(self):
        self.reg = {
            "name": "reg",
            "item": [{"linkId": "g", "type": "group", "item": [{"linkId": "age", "type": "integer"}]}],
        }

    def _reader(self, expression):
        return {
            "name": "assess",
            "item": [{"linkId": "q", "type": "integer", "extension": [_expr("enableWhenExpression", expression)]}],
        }

    def test_nested_path_in_own_questionnaire_passes(self):
        reader = self._reader("%resource.item.where(linkId='age').answer.value < 2")
        reader["item"].append({"linkId": "age", "type": "integer", "extension": [HIDDEN]})
        self.assertEqual(_checks(_package(self.reg, reader), "item-path"), [])

    def test_item_of_another_questionnaire_is_reported(self):
        reader = self._reader("%resource.item.where(linkId='g').item.where(linkId='age').answer.value < 2")
        (finding,) = _checks(_package(self.reg, reader), "item-path")
        self.assertIn("not in this Questionnaire (it is in reg)", finding.message)

    def test_wrong_parent_is_reported(self):
        self.reg["item"].append(
            {
                "linkId": "q",
                "type": "integer",
                "extension": [_expr("enableWhenExpression", "%resource.item.where(linkId='age').answer.value < 2")],
            }
        )
        (finding,) = _checks(_package(self.reg), "item-path")
        self.assertIn("is at g/age", finding.message)


class TestCodes(unittest.TestCase):
    def test_unknown_option_code(self):
        q = {
            "name": "q",
            "item": [
                {"linkId": "s", "type": "choice", "answerOption": [{"valueCoding": {"code": "a"}}]},
                {
                    "linkId": "t",
                    "type": "boolean",
                    "extension": [
                        _expr(
                            "calculatedExpression",
                            "%resource.item.where(linkId='s').answer.where($this.value.code = 'z').exists()",
                        )
                    ],
                },
            ],
        }
        (finding,) = _checks(_package(q), "answer-code")
        self.assertIn("s has no option z", finding.message)

    def test_code_compared_with_boolean(self):
        q = {
            "name": "q",
            "item": [
                {
                    "linkId": "t",
                    "type": "boolean",
                    "extension": [
                        _expr(
                            "calculatedExpression",
                            "%resource.item.where(linkId='s').answer.value.code.where($this = true).exists()",
                        )
                    ],
                }
            ],
        }
        self.assertEqual(len(_checks(_package(q), "code-vs-boolean")), 1)

    def test_visible_choice_without_option(self):
        q = {
            "name": "q",
            "item": [
                {"linkId": "na", "type": "choice", "text": "Cannot be measured"},
                {"linkId": "copy", "type": "choice", "extension": [HIDDEN]},
            ],
        }
        (finding,) = _checks(_package(q), "choice-options")
        self.assertEqual(finding.link_id, "na")


class TestExpressions(unittest.TestCase):
    def test_double_value(self):
        q = {
            "name": "q",
            "item": [
                {
                    "linkId": "d",
                    "type": "display",
                    "extension": [
                        _expr(
                            "calculatedExpression", "x.answer.where($this.exists()).value.where($this.exists()).value"
                        )
                    ],
                }
            ],
        }
        self.assertEqual(len(_checks(_package(q), "double-value")), 1)

    def test_cql_identifier_must_be_defined(self):
        q = {
            "name": "q",
            "extension": [
                {"url": "http://hl7.org/fhir/StructureDefinition/cqf-library", "valueCanonical": "http://x/Library/lib"}
            ],
            "item": [
                {
                    "linkId": "a",
                    "type": "integer",
                    "extension": [_expr("initialExpression", "Calc_a", "text/cql-identifier")],
                },
                {
                    "linkId": "b",
                    "type": "integer",
                    "extension": [_expr("initialExpression", "Calc_b", "text/cql-identifier")],
                },
            ],
        }
        (finding,) = _checks(_package(q, cql={"lib": "library lib\ndefine Calc_a: 1\n"}), "cql-identifier")
        self.assertEqual(finding.link_id, "b")

    def test_singleton_expression(self):
        q = {
            "name": "q",
            "item": [
                {
                    "linkId": "a",
                    "type": "integer",
                    "extension": [_expr("calculatedExpression", "1"), _expr("calculatedExpression", "2")],
                }
            ],
        }
        self.assertEqual(len(_checks(_package(q), "singleton-expression")), 1)


if __name__ == "__main__":
    unittest.main()
