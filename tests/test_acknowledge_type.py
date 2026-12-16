"""odk_type acknowledge is the acknowledge button; legacy odk_type trigger still parses.

The XLSForm question type stays ``trigger`` (the ODK name). The ``trigger`` attribute
on other nodes, and PlanDefinition named-event triggers, are a different concept.
"""

import unittest

from lxml import etree

from tricc_oo.converters.drawio_type_map import TYPE_MAP
from tricc_oo.converters.fhir.questionnaire_item_mapper import get_fhir_item_type
from tricc_oo.converters.xml_to_tricc import add_tricc_base_node
from tricc_oo.models.base import TriccNodeType
from tricc_oo.models.calculate import TriccNodeCalculate
from tricc_oo.models.tricc import TriccNodeActivity, TriccNodeMainStart, TriccNodeTrigger
from tricc_oo.serializers.xls_form import ODK_TRICC_TYPE_MAP, SURVEY_MAP, get_attr_if_exists
from tricc_oo.strategies.input.yaml import NODE_TYPE_MAP


def _parse(odk_type):
    diagram = etree.fromstring('<diagram id="d1"><root/></diagram>')
    activity = TriccNodeActivity(
        id="a1", name="act", label="Act", root=TriccNodeMainStart(id="s1", name="s", label="S")
    )
    entry = TYPE_MAP[odk_type]
    elm = etree.fromstring(
        f'<object id="n1" odk_type="{odk_type}" name="seen" label="I have read this"/>'
    )
    nodes = {}
    add_tricc_base_node(
        diagram,
        nodes,
        entry["model"],
        [elm],
        activity,
        attributes=entry["attributes"],
        mandatory_attributes=entry["mandatory_attributes"],
        defaults=entry.get("defaults"),
    )
    return list(nodes.values())[0]


class TestAcknowledgeOdkType(unittest.TestCase):
    def test_drawio_acknowledge_is_the_button(self):
        node = _parse("acknowledge")
        self.assertIsInstance(node, TriccNodeTrigger)
        self.assertEqual(node.tricc_type, TriccNodeType.acknowledge)

    def test_legacy_trigger_odk_type_is_the_same_button(self):
        node = _parse("trigger")
        self.assertIsInstance(node, TriccNodeTrigger)
        self.assertEqual(node.tricc_type, TriccNodeType.acknowledge)

    def test_xlsform_question_type_stays_trigger(self):
        node = _parse("acknowledge")
        self.assertEqual(ODK_TRICC_TYPE_MAP["acknowledge"], "trigger")
        self.assertEqual(ODK_TRICC_TYPE_MAP["trigger"], "trigger")
        self.assertEqual(get_attr_if_exists(None, node, "type", SURVEY_MAP), "trigger")

    def test_survey_trigger_column_still_reads_the_attribute(self):
        """The XLSForm trigger column is the recalculate-on attribute, not this element."""
        self.assertEqual(SURVEY_MAP["trigger"], "trigger")
        calc = TriccNodeCalculate(id="c1", name="flag", label="Flag", trigger="${age}")
        self.assertEqual(calc.trigger, "${age}")

    def test_yaml_accepts_both_names(self):
        for type_name in ("acknowledge", "trigger"):
            info = NODE_TYPE_MAP[type_name]
            self.assertIs(info["model"], TriccNodeTrigger)
            self.assertEqual(info["tricc_type"], TriccNodeType.acknowledge)

    def test_fhir_item_type(self):
        self.assertEqual(get_fhir_item_type(TriccNodeType.acknowledge), "boolean")
        self.assertEqual(get_fhir_item_type("trigger"), "boolean")
