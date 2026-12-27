"""Tests for not_available title + multiple reason options (ODK/CHT).

See feature/20260902-not-available-title-options.md and
fix/20261204-not-available-single-option.md and
fix/20261227-not-available-without-options.md (bracketed title).
"""

import glob
import unittest

import pytest

from lxml import etree

from tricc_oo.cli import main as cli_main
from tricc_oo.converters.drawio_type_map import TYPE_MAP
from tricc_oo.converters.xml_to_tricc import add_tricc_base_node
from tricc_oo.models.base import TriccNodeType
from tricc_oo.models.tricc import TriccNodeActivity, TriccNodeMainStart, TriccNodeSelectNotAvailable
from tricc_oo.visitors.tricc import split_not_available_label
from tests.helpers import get_node_by_name, load_yaml_project


def _parse_not_available(diagram_xml, object_id="n1"):
    diagram = etree.fromstring(diagram_xml)
    activity = TriccNodeActivity(
        id="a1", name="act", label="Act", root=TriccNodeMainStart(id="s1", name="s", label="S")
    )
    entry = TYPE_MAP[TriccNodeType.not_available]
    elm = diagram.find(f".//*[@id='{object_id}']")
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
    return [n for n in nodes.values() if isinstance(n, TriccNodeSelectNotAvailable)][0]


class TestNotAvailableDrawioParse(unittest.TestCase):
    def test_no_children_box_text_is_the_one_option(self):
        node = _parse_not_available(
            """
            <diagram id="d1">
              <root>
                <object id="n1" odk_type="not_available" name="etat.r.010"
                        label="Weight estimation"/>
              </root>
            </diagram>
            """
        )
        # the box text is the option, stored as 1; the question has no text of its own
        self.assertIsNone(node.label)
        self.assertEqual(len(node.options), 1)
        self.assertEqual(node.options[0].name, "1")
        self.assertEqual(node.options[0].label, "Weight estimation")

    def test_no_children_bracketed_lead_is_the_title(self):
        node = _parse_not_available(
            """
            <diagram id="d1">
              <root>
                <object id="n1" odk_type="not_available" name="etat.r.010"
                        label="[Weight] cannot be measured"/>
              </root>
            </diagram>
            """
        )
        self.assertEqual(node.label, "Weight")
        self.assertEqual(len(node.options), 1)
        self.assertEqual(node.options[0].label, "cannot be measured")

    def test_child_options_keep_title(self):
        node = _parse_not_available(
            """
            <diagram id="d1">
              <root>
                <object id="n1" odk_type="not_available" name="etat.r.010" label="Weight estimation">
                  <mxCell parent="unused"/>
                </object>
                <object id="o1" odk_type="select_option" name="unstable" label="Not stable enough">
                  <mxCell parent="n1"/>
                </object>
                <object id="o2" odk_type="select_option" name="noscale" label="Cannot be measured">
                  <mxCell parent="n1"/>
                </object>
              </root>
            </diagram>
            """
        )
        self.assertEqual(node.label, "Weight estimation")
        self.assertEqual(len(node.options), 2)
        labels = [node.options[i].label for i in sorted(node.options)]
        names = [node.options[i].name for i in sorted(node.options)]
        self.assertEqual(labels, ["Not stable enough", "Cannot be measured"])
        self.assertEqual(names, ["unstable", "noscale"])

    def test_child_option_keeps_authored_name(self):
        node = _parse_not_available(
            """
            <diagram id="d1">
              <root>
                <object id="n1" odk_type="not_available" name="etat.r.010" label="Weight estimation">
                  <mxCell parent="unused"/>
                </object>
                <object id="o1" odk_type="select_option" name="not_stable"
                        label="Not stable enough, Weight cannot be measured">
                  <mxCell parent="n1"/>
                </object>
              </root>
            </diagram>
            """
        )
        self.assertEqual(node.label, "Weight estimation")
        self.assertEqual(len(node.options), 1)
        self.assertEqual(node.options[0].name, "not_stable")
        self.assertEqual(node.options[0].label, "Not stable enough, Weight cannot be measured")


class TestNotAvailableDrawioConstraint(unittest.TestCase):
    def test_constraint_and_message_are_read(self):
        """fix/20261209-not-available-author-constraint.md: the draw.io map read neither."""
        node = _parse_not_available(
            """
            <diagram id="d1">
              <root>
                <object id="n1" odk_type="not_available" name="muac_na" label="MUAC cannot be measured"
                        constraint="&quot;height_choice&quot; != &#39;none&#39;"
                        constraint_message="Height and MUAC are both missing"/>
              </root>
            </diagram>
            """
        )
        self.assertIsNotNone(node.constraint)
        self.assertEqual(node.constraint_message, "Height and MUAC are both missing")


class TestNotAvailableYaml(unittest.TestCase):
    def test_titled_options(self):
        project = load_yaml_project("tests/data/yaml/not_available_titled.yaml")
        activity = project.pages["not_available_titled"]
        node = get_node_by_name(activity, "weight_na")
        self.assertIsInstance(node, TriccNodeSelectNotAvailable)
        self.assertEqual(node.label, "Weight estimation")
        self.assertEqual(len(node.options), 2)
        self.assertEqual(node.options[0].label, "Not stable enough")
        self.assertEqual(node.options[1].label, "Cannot be measured")
        self.assertEqual(node.options[0].name, "unstable")
        self.assertEqual(node.options[1].name, "noscale")

    def test_legacy_yaml_box_text_is_the_one_option(self):
        project = load_yaml_project("tests/data/yaml/not_available_legacy.yaml")
        activity = project.pages["not_available_legacy"]
        node = get_node_by_name(activity, "weight_na")
        self.assertIsInstance(node, TriccNodeSelectNotAvailable)
        self.assertIsNone(node.label)
        self.assertEqual(len(node.options), 1)
        self.assertEqual(node.options[0].name, "1")
        self.assertEqual(node.options[0].label, "Not stable enough, Weight cannot be measured")

    def test_yaml_parent_is_the_question_before(self):
        project = load_yaml_project("tests/data/yaml/not_available_legacy.yaml")
        activity = project.pages["not_available_legacy"]
        node = get_node_by_name(activity, "weight_na")
        self.assertEqual(node.parent.name, "weight")


@pytest.mark.parametrize("fixture", ["not_available_legacy", "not_available_titled"])
def test_cht_form_has_the_choices_and_the_coupling(tmp_path, fixture):
    import pandas as pd

    out = tmp_path / "out"
    assert (
        cli_main(
            ["-i", f"tests/data/yaml/{fixture}.yaml", "-o", str(out), "-I", "YamlStrategy", "-O", "XLSFormCHTStrategy"]
        )
        == 0
    )
    (form,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    choices = pd.read_excel(form, sheet_name="choices", dtype=str).fillna("")
    row = survey[survey["name"] == "weight_na"].iloc[0]
    assert row["type"] == "select_one weight_na"
    assert len(choices[choices["list_name"] == "weight_na"]) >= 1
    # offered only while the weight is empty
    assert row["relevance"] == "coalesce(${weight},'')=''"
    assert row["constraint"] == "coalesce(${weight},'')=''"
    if fixture == "not_available_legacy":
        assert row["label"] == "NO_LABEL"
        assert list(choices[choices["list_name"] == "weight_na"]["value"]) == ["1"]


def test_cht_not_available_keeps_the_author_constraint(tmp_path):
    """fix/20261209-not-available-author-constraint.md: the checkbox's own constraint is joined
    to the "empty value" one, with the author's message; a YAML question reads its constraint."""
    import pandas as pd

    out = tmp_path / "out"
    assert (
        cli_main(
            [
                "-i", "tests/data/yaml/not_available_constraint.yaml", "-o", str(out),
                "-I", "YamlStrategy", "-O", "XLSFormCHTStrategy",
            ]
        )
        == 0
    )
    (form,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    na = survey[survey["name"] == "muac_na"].iloc[0]
    assert "coalesce(${muac},'')=''" in na["constraint"]
    assert "${height_choice}" in na["constraint"] and "'none'" in na["constraint"]
    assert na["constraint_message"] == "Height and MUAC are both missing"
    choice = survey[survey["name"] == "height_choice"].iloc[0]
    assert choice["constraint"] == ".!='other'"
    assert choice["constraint_message"] == "Choose length or height"


def test_cht_not_available_without_constraint_keeps_the_default_message(tmp_path):
    import pandas as pd

    out = tmp_path / "out"
    assert (
        cli_main(
            [
                "-i", "tests/data/yaml/not_available_titled.yaml", "-o", str(out),
                "-I", "YamlStrategy", "-O", "XLSFormCHTStrategy",
            ]
        )
        == 0
    )
    (form,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    na = survey[survey["name"] == "weight_na"].iloc[0]
    assert na["constraint"] == "coalesce(${weight},'')=''"
    assert na["constraint_message"] == "Cannot be selected with a value entered above"


class TestSplitNotAvailableLabel(unittest.TestCase):
    def test_split(self):
        self.assertEqual(split_not_available_label("[MUAC] not measurable"), ("MUAC", "not measurable"))
        self.assertEqual(split_not_available_label("MUAC not measurable"), (None, "MUAC not measurable"))
        self.assertEqual(split_not_available_label("[MUAC]"), (None, "[MUAC]"))
        self.assertEqual(split_not_available_label(None), (None, None))
