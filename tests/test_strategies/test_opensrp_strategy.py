"""
Unit tests for OpenSRPStrategy and supporting FHIR converter utilities.

Run with:
    python -m pytest tests/test_strategies/test_opensrp_strategy.py -v
"""

import json
import unittest
from unittest.mock import MagicMock, patch, PropertyMock


# ---------------------------------------------------------------------------
# FHIR id sanitizer
# ---------------------------------------------------------------------------

class TestFhirIds(unittest.TestCase):
    def test_underscore_replaced(self):
        from tricc_oo.converters.fhir.ids import to_fhir_id, is_valid_fhir_id
        self.assertEqual(to_fhir_id("demo_tricc"), "demo-tricc")
        self.assertEqual(to_fhir_id("demo_tricc", "main", "PD"), "demo-tricc-main-PD")
        self.assertTrue(is_valid_fhir_id(to_fhir_id("demo_tricc-config")))
        self.assertFalse(is_valid_fhir_id("demo_tricc-config"))
        self.assertFalse(is_valid_fhir_id("fhir_formHelper"))

    def test_helper_id(self):
        from tricc_oo.converters.fhir.ids import to_fhir_id
        self.assertEqual(to_fhir_id("demo-tricc", "Helper"), "demo-tricc-Helper")

    def test_fhir_resource_id_is_stable_uuid(self):
        from tricc_oo.converters.fhir.ids import fhir_resource_id, is_uuid_id, is_valid_fhir_id
        a = fhir_resource_id("demo_tricc", "PlanDefinition", "main")
        b = fhir_resource_id("demo_tricc", "PlanDefinition", "main")
        c = fhir_resource_id("demo_tricc", "PlanDefinition", "triage")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertTrue(is_uuid_id(a))
        self.assertTrue(is_valid_fhir_id(a))
        self.assertEqual(len(a), 36)


# ---------------------------------------------------------------------------
# FSH serializer tests (no TRICC model dependencies)
# ---------------------------------------------------------------------------

class TestFshSerializer(unittest.TestCase):
    """Tests for tricc_oo.converters.fhir.fsh_serializer.resource_to_fsh."""

    def setUp(self):
        from tricc_oo.converters.fhir.fsh_serializer import resource_to_fsh
        self.resource_to_fsh = resource_to_fsh

    def test_valueset_basic(self):
        vs = {
            "resourceType": "ValueSet",
            "id": "vs-yesno",
            "url": "http://example.org/ValueSet/vs-yesno",
            "version": "1.0.0",
            "name": "YesNo",
            "title": "Yes / No",
            "status": "active",
            "compose": {
                "include": [
                    {
                        "system": "http://example.org/CodeSystem/yesno",
                        "concept": [
                            {"code": "yes", "display": "Yes"},
                            {"code": "no", "display": "No"},
                        ],
                    }
                ]
            },
        }
        fsh = self.resource_to_fsh(vs)
        self.assertIn("ValueSet: vs-yesno", fsh)
        self.assertIn("^name = \"YesNo\"", fsh)
        self.assertIn("#active", fsh)
        self.assertIn('#yes "Yes"', fsh)
        self.assertIn('#no "No"', fsh)

    def test_library_basic(self):
        lib = {
            "resourceType": "Library",
            "id": "my-lib",
            "name": "MyLib",
            "status": "active",
            "type": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/library-type",
                        "code": "logic-library",
                    }
                ]
            },
            "content": [
                {"contentType": "text/cql", "data": "bGlicmFyeSBNeUxpYg=="},
            ],
        }
        fsh = self.resource_to_fsh(lib)
        self.assertIn("Instance: my-lib", fsh)
        self.assertIn("InstanceOf: Library", fsh)
        self.assertIn("text/cql", fsh)

    def test_plandefinition_basic(self):
        pd = {
            "resourceType": "PlanDefinition",
            "id": "pd-registration",
            "name": "RegistrationPD",
            "status": "active",
            "type": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/plan-definition-type",
                        "code": "eca-rule",
                    }
                ]
            },
            "trigger": [
                {"type": "named-event", "name": "cpg-common-process-registration"}
            ],
            "action": [
                {
                    "title": "Fill registration form",
                    "definitionCanonical": "http://example.org/Questionnaire/registration",
                    "condition": [
                        {
                            "kind": "applicability",
                            "expression": {
                                "language": "text/cql",
                                "expression": "Is Applicable",
                            },
                        }
                    ],
                }
            ],
        }
        fsh = self.resource_to_fsh(pd)
        self.assertIn("Instance: pd-registration", fsh)
        self.assertIn("named-event", fsh)
        self.assertIn("cpg-common-process-registration", fsh)
        self.assertIn("definitionCanonical", fsh)

    def test_composition_basic(self):
        comp = {
            "resourceType": "Composition",
            "id": "comp-demo",
            "title": "Demo Composition",
            "status": "active",
            "type": {
                "coding": [
                    {
                        "system": "http://fhir.org/guides/who/core/CodeSystem/composition-type",
                        "code": "component",
                    }
                ]
            },
            "section": [
                {
                    "title": "Questionnaires",
                    "entry": [
                        {"reference": "Questionnaire/registration"},
                    ],
                }
            ],
        }
        fsh = self.resource_to_fsh(comp)
        self.assertIn("Instance: comp-demo", fsh)
        self.assertIn("InstanceOf: Composition", fsh)
        self.assertIn("Questionnaires", fsh)
        self.assertIn("Questionnaire/registration", fsh)

    def test_binary_basic(self):
        binary = {
            "resourceType": "Binary",
            "id": "bin-config",
            "contentType": "application/json",
            "data": "e30=",
        }
        fsh = self.resource_to_fsh(binary)
        self.assertIn("Instance: bin-config", fsh)
        self.assertIn("application/json", fsh)
        self.assertIn("e30=", fsh)

    def test_generic_fallback(self):
        """Unknown resource types should use the generic fallback."""
        unknown = {
            "resourceType": "UnknownResource",
            "id": "unknown-1",
            "status": "active",
        }
        fsh = self.resource_to_fsh(unknown)
        self.assertIn("Instance: unknown-1", fsh)
        self.assertIn("InstanceOf: UnknownResource", fsh)

    def test_safe_name_special_chars(self):
        """IDs with special characters should produce valid FSH identifiers."""
        from tricc_oo.converters.fhir.fsh_serializer import _safe_name
        self.assertEqual(_safe_name("my form id"), "my_form_id")
        self.assertEqual(_safe_name("123abc"), "R_123abc")


# ---------------------------------------------------------------------------
# Phase 0 smoke test: full pipeline execution for FHIRStrategy + OpenSRPStrategy
# (added as part of FHIR output strategy hardening)
# These tests deliberately use the build harness (like launch.json) for realism.
# ---------------------------------------------------------------------------

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestFHIRPipelineSmoke(unittest.TestCase):
    """Smoke tests that the (currently partial) FHIR pipeline runs end-to-end
    on a real demo graph without crashing (using the same entrypoint as users).
    """

    def test_demo_fhir_build_via_build_script_produces_questionnaire_and_logs(self):
        """Run exactly like the 'DEMO FHIR' launch.json config (simplified)."""
        input_file = "tests/data/demo.drawio"
        self.assertTrue(Path(input_file).exists())

        with tempfile.TemporaryDirectory() as tmpdir:
            cmd = [
                sys.executable, "tests/build.py",
                "-i", input_file,
                "-l", "i",   # info level to keep output readable
                "-o", tmpdir,
                "-t",
                "-O", "FHIRStrategy",
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                env={**os.environ, "PYTHONPATH": "."},
            )

            # The build should succeed (exit 0) even if the strategy is partial
            self.assertEqual(result.returncode, 0, f"build.py failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")

            # Look for the output directory created by the strategy (form_id based)
            out_path = Path(tmpdir)
            json_files = list(out_path.rglob("*.json"))
            map_files = list(out_path.rglob("*.map"))

            self.assertTrue(any("main.json" in str(p) or "questionnaire" in str(p).lower() for p in json_files),
                            "Expected at least one Questionnaire JSON to be written")

            # The improved logging from Phase 0 should be visible
            combined_output = result.stdout + result.stderr
            self.assertIn("FHIRStrategy complete:", combined_output)
            self.assertIn("questionnaires=", combined_output)

            self.assertIn("cql_libraries=", combined_output)


# ---------------------------------------------------------------------------
# Concept mapper tests
# ---------------------------------------------------------------------------

class TestConceptMapper(unittest.TestCase):
    """Tests for tricc_oo.converters.fhir.concept_mapper."""

    def setUp(self):
        from tricc_oo.converters.fhir import concept_mapper as cm
        self.cm = cm

    def test_diagnosis_maps_to_condition(self):
        from tricc_oo.models.base import TriccNodeType
        resource, profile, field = self.cm.get_fhir_resource("diagnosis", TriccNodeType.diagnosis)
        self.assertEqual(resource, "Condition")

    def test_proposed_diagnosis_maps_to_condition(self):
        from tricc_oo.models.base import TriccNodeType
        resource, profile, field = self.cm.get_fhir_resource("diagnosis", TriccNodeType.proposed_diagnosis)
        self.assertEqual(resource, "Condition")

    def test_codesystem_symptom_finding_maps_to_observation(self):
        resource, profile, field = self.cm.get_fhir_resource("Symptom-Finding")
        self.assertEqual(resource, "Observation")

    def test_codesystem_question_maps_to_observation(self):
        resource, _, _ = self.cm.get_fhir_resource("Question")
        self.assertEqual(resource, "Observation")

    def test_integer_value_field(self):
        field = self.cm.get_fhir_value_field("integer")
        self.assertEqual(field, "valueInteger")

    def test_boolean_value_field(self):
        field = self.cm.get_fhir_value_field("boolean")
        self.assertEqual(field, "valueBoolean")

    def test_unknown_value_field_defaults_to_string(self):
        field = self.cm.get_fhir_value_field("unknown_type")
        self.assertEqual(field, "valueString")


# ---------------------------------------------------------------------------
# Questionnaire item mapper tests
# ---------------------------------------------------------------------------

class TestQuestionnaireItemMapper(unittest.TestCase):
    """Tests for tricc_oo.converters.fhir.questionnaire_item_mapper."""

    def setUp(self):
        from tricc_oo.converters.fhir import questionnaire_item_mapper as qim
        self.qim = qim

    def test_select_one_maps_to_choice(self):
        from tricc_oo.models.base import TriccNodeType
        fhir_type = self.qim.get_fhir_item_type(TriccNodeType.select_one)
        self.assertEqual(fhir_type, "choice")
        self.assertFalse(self.qim.is_repeating(TriccNodeType.select_one))

    def test_select_multiple_maps_to_choice_repeating(self):
        from tricc_oo.models.base import TriccNodeType
        fhir_type = self.qim.get_fhir_item_type(TriccNodeType.select_multiple)
        self.assertEqual(fhir_type, "choice")
        self.assertTrue(self.qim.is_repeating(TriccNodeType.select_multiple))

    def test_integer_maps_to_integer(self):
        from tricc_oo.models.base import TriccNodeType
        fhir_type = self.qim.get_fhir_item_type(TriccNodeType.integer)
        self.assertEqual(fhir_type, "integer")

    def test_calculate_is_hidden(self):
        from tricc_oo.models.base import TriccNodeType
        self.assertTrue(self.qim.is_hidden(TriccNodeType.calculate))

    def test_page_should_skip(self):
        from tricc_oo.models.base import TriccNodeType
        self.assertTrue(self.qim.should_skip(TriccNodeType.page))

    def test_note_should_not_skip(self):
        from tricc_oo.models.base import TriccNodeType
        self.assertFalse(self.qim.should_skip(TriccNodeType.note))

    def test_calculate_is_calculate_type(self):
        from tricc_oo.models.base import TriccNodeType
        self.assertTrue(self.qim.is_calculate_type(TriccNodeType.calculate))

    def test_select_one_is_not_calculate_type(self):
        from tricc_oo.models.base import TriccNodeType
        self.assertFalse(self.qim.is_calculate_type(TriccNodeType.select_one))


# ---------------------------------------------------------------------------
# get_process visitor tests
# ---------------------------------------------------------------------------

class TestGetProcess(unittest.TestCase):
    """Tests for tricc_oo.visitors.tricc.get_process."""

    def setUp(self):
        from tricc_oo.visitors.tricc import get_process
        self.get_process = get_process

    def test_none_returns_none(self):
        self.assertIsNone(self.get_process(None))

    def test_main_start_returns_process(self):
        from tricc_oo.models.tricc import TriccNodeMainStart
        node = MagicMock(spec=TriccNodeMainStart)
        node.process = "registration"
        # Make isinstance check work
        with patch("tricc_oo.visitors.tricc.isinstance", side_effect=lambda obj, cls: cls is TriccNodeMainStart):
            result = self.get_process(node)
        self.assertEqual(result, "registration")

    def test_node_with_no_activity_returns_none(self):
        node = MagicMock()
        node.activity = None
        node.prev_nodes = []
        # Not a TriccNodeMainStart
        from tricc_oo.models.tricc import TriccNodeMainStart
        self.assertNotIsInstance(node, TriccNodeMainStart)
        result = self.get_process(node)
        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# OpenSRPStrategy unit tests (mocked project)
# ---------------------------------------------------------------------------

class TestOpenSRPStrategyInit(unittest.TestCase):
    """Smoke tests for OpenSRPStrategy instantiation."""

    def _make_mock_project(self):
        """Build a minimal mock TriccIntervention."""
        project = MagicMock()
        project.nodes = {}
        project.edges = {}
        project.form_id = "demo"
        project.version = "1.0.0"
        project.config = None
        return project

    def test_instantiation(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        self.assertIsNotNone(strategy)
        self.assertIsInstance(strategy.plan_definitions, dict)

    def test_generate_intervention_plandefinition_structure(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        from tricc_oo.converters.fhir.related_person import AVAILABLE_CARE_NAMED_EVENT
        from tricc_oo.visitors.utils import PROCESS_ORDER
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "questionnaire-registration",
                "title": "Registration",
                "item": [{"linkId": "a", "type": "boolean"}],
            }
        }
        strategy.process_chain = ["registration"]
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        self.assertEqual(pd["resourceType"], "PlanDefinition")
        self.assertEqual(pd["status"], "active")
        self.assertFalse(pd.get("experimental", True))
        # Single wrapper action carries available-care once, "at the PD level"
        top_actions = pd.get("action", [])
        self.assertEqual(len(top_actions), 1)
        wrapper = top_actions[0]
        wrapper_trigger_names = [t.get("name", "") for t in wrapper.get("trigger", [])]
        self.assertEqual(wrapper_trigger_names, [AVAILABLE_CARE_NAMED_EVENT])
        # 1 process = 1 nested child action = 1 Questionnaire
        actions = wrapper.get("action", [])
        self.assertEqual(len(actions), 1)
        triggers = actions[0].get("trigger", [])
        self.assertTrue(any(t.get("type") == "named-event" for t in triggers))
        trigger_names = [t.get("name", "") for t in triggers]
        self.assertTrue(any("registration" in n for n in trigger_names))
        # available-care no longer repeats on the child action (moved to the wrapper)
        self.assertNotIn(AVAILABLE_CARE_NAMED_EVENT, trigger_names)
        # tricc-process / tricc-process-order extensions on the child action
        extensions = {e["url"]: e for e in actions[0].get("extension", [])}
        self.assertTrue(any(u.endswith("tricc-process") for u in extensions))
        self.assertTrue(any(u.endswith("tricc-process-order") for u in extensions))
        order_ext = next(e for u, e in extensions.items() if u.endswith("tricc-process-order"))
        self.assertEqual(order_ext["valueInteger"], PROCESS_ORDER["registration"])
        # in hundreds since feature/20261224-dmn-dispatch.md (C2)
        self.assertEqual(order_ext["valueInteger"], 300)
        process_ext = next(e for u, e in extensions.items() if u.endswith("tricc-process"))
        self.assertEqual(process_ext["valueString"], "registration")
        # openSRP Start care: definitionCanonical → Questionnaire (direct launch)
        from tricc_oo.converters.fhir.ids import is_uuid_id
        def_can = actions[0].get("definitionCanonical", "")
        self.assertIn("Questionnaire/", def_can, def_can)
        self.assertFalse(def_can.startswith("#"), def_can)
        self.assertIsNone(actions[0].get("transform"))
        self.assertTrue(is_uuid_id(pd["id"]), pd["id"])
        self.assertFalse(pd.get("contained") or [])

    def test_generate_intervention_plandefinition_cql_applicability(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        from tricc_oo.models.project_config import TriccInterventionConfig

        project = self._make_mock_project()
        project.config = TriccInterventionConfig(
            id="pediatrics",
            title="Pediatrics",
            activity=["child/*"],
            start=[{"on": "demand", "condition": "AgeInMonths() >= 2"}],
        )
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "questionnaire-registration",
                "title": "Registration",
                "item": [{"linkId": "a", "type": "boolean"}],
            }
        }
        strategy.process_chain = ["registration"]
        strategy.libraries = {"Helper": {"id": "helper-id", "url": "http://example.org/Library/demo-Helper"}}
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        self.assertEqual(pd["title"], "Pediatrics")
        wrapper = pd["action"][0]
        condition = wrapper.get("condition") or []
        self.assertEqual(len(condition), 1)
        self.assertEqual(condition[0]["kind"], "applicability")
        # the condition names a Helper define (fix/20261208-pd-condition-identifier.md)
        self.assertEqual(
            condition[0]["expression"], {"language": "text/cql-identifier", "expression": "available-care"}
        )
        # the Helper is the primary library, where the identifier resolves
        self.assertEqual(pd["library"][0], "http://example.org/Library/demo-Helper")
        self.assertEqual([t["name"] for t in wrapper["trigger"]], ["available-care"])

    def test_start_condition_is_a_helper_define(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        from tricc_oo.models.project_config import TriccInterventionConfig

        project = self._make_mock_project()
        project.config = TriccInterventionConfig(
            id="pediatrics",
            title="Pediatrics",
            activity=["child/*"],
            start=[{"on": "demand", "condition": "AgeInDays() > 61"}],
        )
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._helper_defines = {}
        strategy.cql_defines = {}
        strategy._assemble_cql_libraries()
        self.assertEqual(strategy._helper_defines["available-care"], "AgeInDays() > 61")

    def test_task_started_intervention_is_not_available_care(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        from tricc_oo.models.project_config import TriccInterventionConfig

        project = self._make_mock_project()
        project.config = TriccInterventionConfig(
            id="after_test",
            title="After test",
            activity=["child/*"],
            start=[{"on": "task"}],
        )
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "questionnaire-registration",
                "title": "Registration",
                "item": [{"linkId": "a", "type": "boolean"}],
            }
        }
        strategy.process_chain = ["registration"]
        wrapper = strategy.generate_intervention_plandefinition("1.0.0")["action"][0]
        # started from its task only: Start care does not offer it
        self.assertNotIn("trigger", wrapper)
        self.assertNotIn("condition", wrapper)

    def _subject_strategy(self, subject=None):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        from tricc_oo.models.project_config import TriccInterventionConfig

        project = self._make_mock_project()
        extra = {"subject": subject} if subject else {}
        project.config = TriccInterventionConfig(id="facility", title="Facility", activity=["f/*"], **extra)
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "resourceType": "Questionnaire",
                "id": "questionnaire-registration",
                "title": "Registration",
                "item": [{"linkId": "a", "type": "boolean"}],
            }
        }
        strategy.process_chain = ["registration"]
        return strategy

    def test_plan_definition_and_questionnaire_carry_the_subject(self):
        # feature/20261208-intervention-subject.md
        strategy = self._subject_strategy("Location")
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        self.assertEqual(
            pd["subjectCodeableConcept"],
            {"coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "Location"}]},
        )
        q = strategy.ensure_opensrp_questionnaire_fields(strategy.questionnaires["registration"])
        self.assertEqual(q["subjectType"], ["Location"])

    def test_default_subject_is_patient(self):
        strategy = self._subject_strategy()
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        self.assertEqual(pd["subjectCodeableConcept"]["coding"][0]["code"], "Patient")
        q = strategy.ensure_opensrp_questionnaire_fields(strategy.questionnaires["registration"])
        self.assertEqual(q["subjectType"], ["Patient"])

    def test_link_follow_up_related_action(self):
        import tempfile
        from tricc_oo.models.project_config import TriccInterventionConfig
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy

        with tempfile.TemporaryDirectory() as tmp:
            parent_project = self._make_mock_project()
            parent_project.config = TriccInterventionConfig(
                id="pediatrics", title="Pediatrics", activity=["a/*"]
            )
            parent = OpenSRPStrategy(parent_project, tmp)
            parent._form_id = "demo"
            parent.questionnaires = {
                "registration": {
                    "id": "demo-registration",
                    "title": "Registration",
                    "item": [{"linkId": "a", "type": "boolean"}],
                }
            }
            parent.process_chain = ["registration"]
            parent.plan_definitions["intervention"] = parent.generate_intervention_plandefinition("1.0.0")
            child_cfg = TriccInterventionConfig(
                id="pediatrics_followup",
                title="Pediatrics follow-up",
                activity=["b/*"],
                start=[
                    {
                        "on": "task",
                        "intervention": "pediatrics",
                        "condition": "classification = 'pneumonia'",
                        "due": "3 d",
                        "window": {"after": "4 d"},
                    }
                ],
            )
            child_project = self._make_mock_project()
            child_project.config = child_cfg
            child = OpenSRPStrategy(child_project, tmp)
            child._form_id = "fup"
            child.questionnaires = {
                "registration": {
                    "id": "fup-q",
                    "url": "https://fhir.tricc.io/Questionnaire/fup-q",
                }
            }
            child.process_chain = ["registration"]
            parent.link_follow_up(child, child_cfg.start[0])
            follow = parent.plan_definitions["intervention"]["action"][0]["action"][-1]
            self.assertEqual(follow["relatedAction"][0]["relationship"], "after-end")
            self.assertEqual(follow["relatedAction"][0]["offsetDuration"]["value"], 3)
            self.assertEqual(follow["relatedAction"][0]["offsetDuration"]["code"], "d")
            self.assertIn("ActivityDefinition/", follow["definitionCanonical"])
            self.assertEqual(
                follow["condition"][0]["expression"]["expression"],
                "classification = 'pneumonia'",
            )
            self.assertTrue(parent.activity_definitions)
            from pathlib import Path
            ad_files = list(Path(tmp).glob("activity-definition/*.json"))
            self.assertTrue(ad_files, "ActivityDefinition JSON should be written")
            parent.validate()

    def test_generate_intervention_plandefinition_multi_process(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "demo-registration",
                "title": "Registration",
                "item": [{"linkId": "x", "type": "boolean"}],
            },
            "triage": {
                "id": "demo-triage",
                "title": "Triage",
                "item": [{"linkId": "y", "type": "boolean"}],
            },
        }
        strategy.process_chain = ["registration", "triage"]
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        # One nested child action per process, in graph discovery order
        actions = pd["action"][0]["action"]
        self.assertEqual(len(actions), 2)
        for action, process in zip(actions, ["registration", "triage"]):
            def_can = action.get("definitionCanonical", "")
            self.assertIn(f"demo-{process}", def_can, def_can)

    def test_generate_intervention_plandefinition_unknown_process_order(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        from tricc_oo.visitors.utils import PROCESS_ORDER
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "demo-registration",
                "item": [{"linkId": "x", "type": "boolean"}],
            },
            "custom-process": {
                "id": "demo-custom-process",
                "item": [{"linkId": "y", "type": "boolean"}],
            },
        }
        strategy.process_chain = ["registration", "custom-process"]
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        actions = pd["action"][0]["action"]
        orders = {}
        for action in actions:
            proc = next(
                e["valueString"] for e in action["extension"] if e["url"].endswith("tricc-process")
            )
            orders[proc] = next(
                e["valueInteger"] for e in action["extension"] if e["url"].endswith("tricc-process-order")
            )
        self.assertEqual(orders["registration"], PROCESS_ORDER["registration"])
        # unrecognized process name gets the next free slot after the highest known order
        self.assertEqual(orders["custom-process"], max(PROCESS_ORDER.values()) + 10)
        self.assertEqual(orders["custom-process"], 1510)

    def test_prune_empty_questionnaires(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "q-reg",
                "item": [],
            },
            "main": {
                "id": "q-main",
                "item": [{"linkId": "happy", "type": "boolean"}],
            },
        }
        strategy.cql_defines = {"registration": ["define X: true"], "main": ["define Y: true"]}
        strategy._prune_empty_questionnaires()
        self.assertNotIn("registration", strategy.questionnaires)
        self.assertIn("main", strategy.questionnaires)
        self.assertNotIn("registration", strategy.cql_defines)

    def test_prune_drops_questionnaire_whose_only_item_is_an_empty_group(self):
        """A start-node-only page renders nothing and violates que-1 — never emit it.

        See fix/20260909-opensrp-empty-main-questionnaire-dangling-library.md.
        """
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "main": {
                "id": "q-main",
                # Exactly what a "Main Start" page produced before this fix
                "item": [{"linkId": "nstart", "text": "Main Start", "type": "group"}],
            },
            "registration": {
                "id": "q-reg",
                "item": [{"linkId": "grp", "type": "group", "item": [
                    {"linkId": "age", "type": "integer"},
                ]}],
            },
        }
        strategy.cql_defines = {"main": ["define Y: true"]}
        strategy._prune_empty_questionnaires()
        self.assertNotIn("main", strategy.questionnaires)
        self.assertNotIn("main", strategy.cql_defines)
        self.assertIn("registration", strategy.questionnaires)

    def test_task_structuremap_chains_next_process(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {
                "id": "questionnaire-registration",
                "item": [{"linkId": "a", "type": "string"}],
            },
            "main": {
                "id": "questionnaire-main",
                "item": [{"linkId": "b", "type": "boolean"}],
            },
        }
        # Graph discovery order (not hardcoded CPG list)
        strategy.process_chain = ["registration", "main"]
        sm = strategy.generate_task_structuremap("registration", "1.0.0")
        self.assertIsNotNone(sm)
        self.assertEqual(sm["resourceType"], "StructureMap")
        group_names = [g.get("name") for g in sm.get("group", [])]
        self.assertIn("extractThisTask", group_names)
        self.assertIn("extractNextTaskOnDone", group_names)
        # reasonReference targets
        this_rules = sm["group"][0]["rule"][0]["target"][0]["parameter"][0]["valueId"]
        self.assertEqual(this_rules, "Questionnaire/questionnaire-registration")
        next_rules = sm["group"][1]["rule"][0]["target"][0]["parameter"][0]["valueId"]
        self.assertEqual(next_rules, "Questionnaire/questionnaire-main")
        # last process has no next Task group
        sm_last = strategy.generate_task_structuremap("main", "1.0.0")
        last_groups = [g.get("name") for g in sm_last.get("group", [])]
        self.assertIn("extractThisTask", last_groups)
        self.assertNotIn("extractNextTaskOnDone", last_groups)

    def test_is_questionnaire_empty(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        self.assertTrue(OpenSRPStrategy.is_questionnaire_empty(None))
        self.assertTrue(OpenSRPStrategy.is_questionnaire_empty({"item": []}))
        self.assertTrue(OpenSRPStrategy.is_questionnaire_empty({}))
        self.assertFalse(
            OpenSRPStrategy.is_questionnaire_empty(
                {"item": [{"linkId": "x", "type": "boolean"}]}
            )
        )

    def test_is_questionnaire_empty_is_recursive(self):
        """Only group/display items anywhere in the tree == nothing to render."""
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        # single childless group (the "Main Start" shape)
        self.assertTrue(
            OpenSRPStrategy.is_questionnaire_empty(
                {"item": [{"linkId": "g", "type": "group"}]}
            )
        )
        # nested groups + a display, still no answer anywhere
        self.assertTrue(
            OpenSRPStrategy.is_questionnaire_empty({"item": [
                {"linkId": "g1", "type": "group", "item": [
                    {"linkId": "g2", "type": "group", "item": [
                        {"linkId": "note", "type": "display", "text": "hello"},
                    ]},
                ]},
            ]})
        )
        # one answerable item deep in the tree is enough to keep it
        self.assertFalse(
            OpenSRPStrategy.is_questionnaire_empty({"item": [
                {"linkId": "g1", "type": "group", "item": [
                    {"linkId": "g2", "type": "group", "item": [
                        {"linkId": "q", "type": "string"},
                    ]},
                ]},
            ]})
        )

    def test_no_cql_input_extension_when_library_missing(self):
        """cqlInputResources must not point at a Library that was never generated."""
        from tricc_oo.strategies.output.opensrp import (
            OpenSRPStrategy,
            FHIRCORE_EXT_CQL_INPUT,
            FHIRCORE_EXT_PLAN_DEFINITIONS,
        )
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "main": {"id": "q-main", "item": [{"linkId": "a", "type": "string"}]},
            "registration": {"id": "q-reg", "item": [{"linkId": "b", "type": "string"}]},
        }
        # only 'registration' produced CQL
        strategy.libraries = {"registration": {"id": "lib-reg"}}
        pd = {"id": "pd-1"}

        strategy._wire_questionnaire_extensions("main", pd, "1.0.0")
        main_urls = [e["url"] for e in strategy.questionnaires["main"]["extension"]]
        self.assertNotIn(FHIRCORE_EXT_CQL_INPUT, main_urls)
        self.assertIn(FHIRCORE_EXT_PLAN_DEFINITIONS, main_urls)

        strategy._wire_questionnaire_extensions("registration", pd, "1.0.0")
        reg_exts = strategy.questionnaires["registration"]["extension"]
        cql = [e for e in reg_exts if e["url"] == FHIRCORE_EXT_CQL_INPUT]
        self.assertEqual(len(cql), 1)
        self.assertTrue(cql[0]["valueReference"]["reference"].endswith("/Library/lib-reg"))

    def test_plandefinition_library_lists_only_generated_libraries(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {
            "registration": {"id": "q-reg", "item": [{"linkId": "b", "type": "string"}]},
            "main": {"id": "q-main", "item": [{"linkId": "a", "type": "string"}]},
        }
        strategy.process_chain = ["registration", "main"]
        strategy.libraries = {"registration": {"id": "lib-reg"}}
        pd = strategy.generate_intervention_plandefinition("1.0.0")
        self.assertEqual(
            pd["library"], [f"{strategy.base_url}/Library/lib-reg"]
        )

    def test_generate_composition_structure(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy
        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy._form_id = "demo"
        strategy.questionnaires = {}
        strategy.plan_definitions = {}
        strategy.structuremaps = {}
        strategy.valuesets = {}
        strategy.binaries = []
        comp = strategy.generate_composition("1.0.0")
        self.assertEqual(comp["resourceType"], "Composition")
        self.assertIn("section", comp)
        section_titles = [s.get("title", "") for s in comp["section"]]
        self.assertIn("Libraries", section_titles)

    def test_stamp_package_app_id_tags_includes_image_binaries(self):
        from tricc_oo.strategies.output.opensrp import (
            APP_ID_TAG_SYSTEM,
            DEFAULT_OPENSRP_APP_ID,
            OpenSRPStrategy,
        )

        project = self._make_mock_project()
        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy.binaries = [
            {
                "resourceType": "Binary",
                "id": "img-1",
                "contentType": "image/png",
                "data": "aGVsbG8=",
            }
        ]
        strategy._stamp_package_app_id_tags()
        tags = strategy.binaries[0]["meta"]["tag"]
        self.assertTrue(
            any(
                t.get("system") == APP_ID_TAG_SYSTEM
                and t.get("code") == DEFAULT_OPENSRP_APP_ID
                for t in tags
            ),
            tags,
        )


# ---------------------------------------------------------------------------
# RelatedPerson contract helpers
# ---------------------------------------------------------------------------


class TestRelatedPersonContract(unittest.TestCase):
    def test_build_related_person_patient_is_child(self):
        from tricc_oo.converters.fhir.related_person import build_related_person

        rp = build_related_person(
            child_patient_id_or_ref="jean",
            guardian_patient_id_or_ref="marie",
            role="mother",
            related_person_id="rp-1",
            guardian_display_name="Marie",
        )
        self.assertEqual(rp["resourceType"], "RelatedPerson")
        self.assertEqual(rp["patient"]["reference"], "Patient/jean")
        self.assertEqual(rp["relationship"][0]["coding"][0]["code"], "MTH")
        ident = rp["identifier"][0]
        self.assertEqual(ident["use"], "secondary")
        self.assertEqual(ident["type"]["coding"][0]["code"], "PI")
        self.assertEqual(ident["system"], "urn:ietf:rfc:3986")
        self.assertEqual(ident["value"], "Patient/marie")

    def test_guardian_role_uses_guard(self):
        from tricc_oo.converters.fhir.related_person import build_related_person

        rp = build_related_person(
            child_patient_id_or_ref="Patient/c1",
            guardian_patient_id_or_ref="Patient/g1",
            role="guardian",
        )
        self.assertEqual(rp["relationship"][0]["coding"][0]["code"], "GUARD")

    def test_unknown_role_raises(self):
        from tricc_oo.converters.fhir.related_person import relationship_coding

        with self.assertRaises(ValueError):
            relationship_coding("cousin")


# ---------------------------------------------------------------------------
# CQL → ELM in the push script (feature/20261208-opensrp-library-elm.md)
# ---------------------------------------------------------------------------

_REPO = Path(__file__).resolve().parents[2]
_FEVER_YAML = _REPO / "tests" / "data" / "yaml" / "fever_encounter_populate.yaml"

# Records every PUT body instead of uploading: the push script must never reach a server here.
# Other calls (the Maven jar downloads of compile-cql.sh) go to the real curl.
_FAKE_CURL = r"""#!/usr/bin/env bash
args=("$@")
out="" data="" url="" method=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -w) shift 2 ;;
    -X) method="$2"; shift 2 ;;
    -H|-d) shift 2 ;;
    --data-binary) data="${2#@}"; shift 2 ;;
    http*) url="$1"; shift ;;
    *) shift ;;
  esac
done
if [[ "$method" != "PUT" ]]; then
  [[ -n "$REAL_CURL" ]] || { echo "fake curl: no real curl for $url" >&2; exit 7; }
  exec "$REAL_CURL" "${args[@]}"
fi
n=$(ls "$PUT_LOG" | wc -l)
cp "$data" "$PUT_LOG/$n.json"
printf '%s %s\n' "$method" "$url" > "$PUT_LOG/$n.url"
[[ -n "$out" ]] && printf '{}' > "$out"
printf '200'
"""


def _find_jdk():
    """Return (java, javac) from JAVA_HOME or PATH, or None when either is missing."""
    import shutil

    home = os.environ.get("JAVA_HOME")
    if home and Path(home, "bin", "javac").is_file():
        return str(Path(home, "bin", "java")), str(Path(home, "bin", "javac"))
    java, javac = shutil.which("java"), shutil.which("javac")
    return (java, javac) if java and javac else None


class _PushScriptCase(unittest.TestCase):
    """Builds the fever fixture with OpenSRPStrategy once and runs its push script offline."""

    package: Path
    # extra tests/build.py arguments
    build_args: tuple = ()

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        out = Path(cls._tmp.name) / "out"
        result = subprocess.run(
            [sys.executable, "tests/build.py", "-i", str(_FEVER_YAML), "-o", str(out),
             "-I", "YamlStrategy", "-O", "OpenSRPStrategy", "-l", "w", *cls.build_args],
            capture_output=True, text=True, timeout=300, cwd=_REPO,
            env={**os.environ, "PYTHONPATH": str(_REPO)},
        )
        if result.returncode != 0:
            raise AssertionError(f"build failed:\n{result.stdout}\n{result.stderr}")
        cls.package = out / "fever-triage"
        # The seeded .env points at a real server; the tests must not load it.
        (cls.package / ".env").unlink()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _copy_package(self) -> Path:
        import shutil

        dest = Path(self._tmp.name) / f"pkg-{self.id().rsplit('.', 1)[-1]}"
        shutil.copytree(self.package, dest)
        return dest

    def _push(self, package: Path, path_dirs, extra_env=None, content_dir: Path = None):
        """Run push-to-fhir.sh with the fake curl first on PATH; return (result, PUT bodies)."""
        import shutil

        stub = package / "_stub"
        log = package / "_puts"
        stub.mkdir()
        log.mkdir()
        curl = stub / "curl"
        curl.write_text(_FAKE_CURL)
        curl.chmod(0o755)
        env = {
            "HOME": os.environ.get("HOME", "/tmp"),
            "PATH": os.pathsep.join([str(stub), *path_dirs]),
            "PUT_LOG": str(log),
            "REAL_CURL": shutil.which("curl") or "",
            "SKIP_AUTH": "1",
            "FHIR_BASE_URL": "http://fhir.invalid/fhir",
            # StructureMaps need the FML compiler, which is not under test here.
            "FHIR_RESOURCE_TYPES": "Library,Questionnaire",
            **(extra_env or {}),
        }
        result = subprocess.run(
            ["bash", str(package / "push-to-fhir.sh"), str(content_dir or package)],
            capture_output=True, text=True, timeout=600, cwd=package, env=env,
        )
        bodies = {}
        for url_file in sorted(log.glob("*.url")):
            url = url_file.read_text().split()[1]
            bodies[url] = json.loads(url_file.with_suffix(".json").read_text())
        return result, bodies

    @staticmethod
    def _libraries(bodies):
        return {b["name"]: b for b in bodies.values() if b.get("resourceType") == "Library"}


class TestPushScriptCqlTemplates(unittest.TestCase):
    """The package carries the CQL compiler next to the StructureMap one."""

    def test_package_has_cql_compiler_and_push_calls_it(self):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            OpenSRPStrategy._copy_push_scripts(MagicMock(), base)
            script = base / "compile-cql.sh"
            self.assertTrue(script.is_file())
            self.assertTrue(os.access(script, os.X_OK))
            java = (base / "CompileCql.java").read_text()
            self.assertIn("public final class CompileCql", java)
            for option in ("EnableAnnotations,EnableLocators,DisableListDemotion,DisableListPromotion,",
                           "signatureLevel=All,compatibilityLevel=1.5,errorLevel=Info"):
                self.assertIn(option, java)
            self.assertIn('CQL_VER="${FHIR_CQL_TRANSLATOR_VERSION:-3.8.0}"', script.read_text())
            push = (base / "push-to-fhir.sh").read_text()
            self.assertIn("compile-cql.sh", push)
            self.assertIn("SKIP_CQL_COMPILE", push)
            self.assertIn("application/elm+json", push)


class TestPushScriptWithoutJava(_PushScriptCase):
    """No Java and no docker: warn and upload the Libraries as CQL only."""

    def test_no_toolchain_uploads_cql_only(self):
        import shutil

        package = self._copy_package()
        tools = package / "_tools"
        tools.mkdir()
        for name in ("bash", "python3", "find", "sort", "mktemp", "rm", "head", "cat", "tr", "dirname",
                     "basename", "chmod", "cp", "ls", "wc", "mkdir", "cmp", "id", "env"):
            found = shutil.which(name)
            if found:
                (tools / name).symlink_to(found)
        result, bodies = self._push(package, [str(tools)], {"JAVA_HOME": ""})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no Java and no docker", result.stderr)
        libraries = self._libraries(bodies)
        self.assertEqual(len(libraries), len(list(package.rglob("Library-*.json"))))
        for lib in libraries.values():
            self.assertEqual([c["contentType"] for c in lib["content"]], ["text/cql"])

    def test_skip_cql_compile_uploads_cql_only(self):
        package = self._copy_package()
        result, bodies = self._push(package, os.environ["PATH"].split(os.pathsep), {"SKIP_CQL_COMPILE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("compile-cql.sh " + str(package), result.stdout)
        for lib in self._libraries(bodies).values():
            self.assertEqual([c["contentType"] for c in lib["content"]], ["text/cql"])


@unittest.skipUnless(_find_jdk(), "needs a JDK (java + javac on PATH or in JAVA_HOME)")
class TestPushScriptCompilesCql(_PushScriptCase):
    """With a JDK the push script compiles the CQL and sends the ELM with each Library."""

    def _env(self):
        java, _ = _find_jdk()
        return {"JAVA_HOME": str(Path(java).parent.parent)}

    def test_libraries_carry_cql_then_elm(self):
        import base64

        package = self._copy_package()
        result, bodies = self._push(package, os.environ["PATH"].split(os.pathsep), self._env())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        libraries = self._libraries(bodies)
        self.assertEqual(len(libraries), len(list(package.rglob("Library-*.json"))), sorted(libraries))
        for name, lib in libraries.items():
            types = [c["contentType"] for c in lib["content"]]
            self.assertEqual(types, ["text/cql", "application/elm+json"], name)
            elm = json.loads(base64.b64decode(lib["content"][1]["data"]))
            self.assertEqual(elm["library"]["identifier"]["id"], name)
            info = next(a for a in elm["library"]["annotation"] if a.get("type") == "CqlToElmInfo")
            self.assertEqual(info["translatorVersion"], "3.8.0")
            self.assertEqual(info["translatorOptions"],
                             "EnableAnnotations,EnableLocators,DisableListDemotion,DisableListPromotion")
            self.assertEqual(info["signatureLevel"], "All")
            # Compacted: only the CqlToElmInfo annotation, no localId / locator.
            self.assertEqual(len(elm["library"]["annotation"]), 1, name)
            text = json.dumps(elm["library"]["statements"])
            for key in ('"localId"', '"locator"', '"annotation"'):
                self.assertNotIn(key, text, name)
        # The segment library includes the Helper, resolved from library/.
        child = next(lib for name, lib in libraries.items() if not name.endswith("Helper"))
        elm = json.loads(base64.b64decode(child["content"][1]["data"]))
        includes = [i["path"] for i in elm["library"]["includes"]["def"]]
        self.assertIn("fever-triage-Helper", includes)
        # The other resources are still sent.
        self.assertTrue(any("/Questionnaire/" in url for url in bodies))

    def test_export_folder_as_content_dir_compiles_the_package_libraries(self):
        """push-to-fhir.sh is usually given the export folder (CodeSystems on top, the package
        with library/ one level down): its Libraries still get their ELM."""
        import shutil

        export = Path(self._tmp.name) / "export-folder"
        package = export / "fever_triage"
        shutil.copytree(self.package, package)
        result, bodies = self._push(
            package, os.environ["PATH"].split(os.pathsep), self._env(), content_dir=export
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("compile-cql.sh " + str(package / "library"), result.stdout)
        libraries = self._libraries(bodies)
        self.assertTrue(libraries)
        for name, lib in libraries.items():
            types = [c["contentType"] for c in lib["content"]]
            self.assertEqual(types, ["text/cql", "application/elm+json"], name)

    def test_broken_cql_stops_the_upload(self):
        package = self._copy_package()
        child = next(p for p in (package / "library").glob("*.cql") if not p.stem.endswith("Helper"))
        child.write_text(child.read_text() + "\ndefine \"Broken\": NoSuchThing + 1\n")
        result, bodies = self._push(package, os.environ["PATH"].split(os.pathsep), self._env())
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("E_CQL_COMPILE", result.stderr)
        self.assertIn(child.name, result.stderr)
        self.assertEqual(bodies, {})


# ---------------------------------------------------------------------------
# The target app id (feature/20261216-opensrp-app-id.md)
# ---------------------------------------------------------------------------


def _app_id_tags(resource):
    from tricc_oo.strategies.output.opensrp import APP_ID_TAG_SYSTEM

    return [t["code"] for t in resource["meta"]["tag"] if t.get("system") == APP_ID_TAG_SYSTEM]


class TestOpenSRPAppId(unittest.TestCase):
    """Where the app id comes from, and the tags it gives."""

    def setUp(self):
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for var in ("OPENSRP_APP_ID", "FHIR_APP_ID"):
            os.environ.pop(var, None)

    @staticmethod
    def _project(app_id=None):
        from tricc_oo.models.project_config import TriccProjectConfig
        from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy

        outputs = {"opensrp": {"app_id": app_id}} if app_id is not None else {}
        return BaseInputStrategy.new_project(TriccProjectConfig(outputs=outputs))

    @staticmethod
    def _strategy(project):
        from tricc_oo.strategies.output.opensrp import OpenSRPStrategy

        strategy = OpenSRPStrategy(project, "/tmp/opensrp_test_out")
        strategy.questionnaires = {"main": {"resourceType": "Questionnaire", "id": "q1"}}
        return strategy

    def test_tricc_yaml(self):
        strategy = self._strategy(self._project("bkm"))
        self.assertEqual(strategy.app_ids, ["bkm"])
        self.assertEqual(strategy.app_id_source, "outputs.opensrp.app_id")
        strategy._stamp_package_app_id_tags()
        self.assertEqual(_app_id_tags(strategy.questionnaires["main"]), ["bkm"])

    def test_tricc_yaml_wins_over_environment(self):
        os.environ["OPENSRP_APP_ID"] = "fromenv"
        self.assertEqual(self._strategy(self._project("bkm")).app_ids, ["bkm"])

    def test_cli_wins_over_tricc_yaml(self):
        from tricc_oo.models.project_config import TriccProjectConfig
        from tricc_oo.runner import apply_cli_app_ids
        from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy

        config = TriccProjectConfig(outputs={"opensrp": {"app_id": "cdss"}})
        apply_cli_app_ids(config, ["bkm", "other,bkm"])
        strategy = self._strategy(BaseInputStrategy.new_project(config))
        self.assertEqual(strategy.app_ids, ["bkm", "other"])
        apply_cli_app_ids(config, None)
        self.assertEqual(config.outputs["opensrp"]["app_id"], ["bkm", "other,bkm"])

    def test_cli_option_parsed(self):
        from tricc_oo.cli import parse_args

        self.assertEqual(parse_args(["--app-id", "bkm", "--app-id", "x,y"]).app_ids, ["bkm", "x,y"])
        self.assertIsNone(parse_args([]).app_ids)

    def test_environment(self):
        os.environ["FHIR_APP_ID"] = "fromfhir"
        strategy = self._strategy(self._project())
        self.assertEqual((strategy.app_ids, strategy.app_id_source), (["fromfhir"], "FHIR_APP_ID"))
        os.environ["OPENSRP_APP_ID"] = "fromopensrp"
        self.assertEqual(self._strategy(self._project()).app_ids, ["fromopensrp"])

    def test_default_warns(self):
        from tricc_oo.strategies.output.opensrp import DEFAULT_OPENSRP_APP_ID

        strategy = self._strategy(self._project())
        self.assertEqual(strategy.app_ids, [DEFAULT_OPENSRP_APP_ID])
        with self.assertLogs("default", level="WARNING") as logs:
            strategy._stamp_package_app_id_tags()
        self.assertIn("W_OPENSRP_APP_ID_DEFAULT", "\n".join(logs.output))
        self.assertEqual(_app_id_tags(strategy.questionnaires["main"]), [DEFAULT_OPENSRP_APP_ID])

    def test_set_app_id_does_not_warn(self):
        strategy = self._strategy(self._project("bkm"))
        with self.assertLogs("default", level="INFO") as logs:
            strategy._stamp_package_app_id_tags()
        text = "\n".join(logs.output)
        self.assertNotIn("W_OPENSRP_APP_ID_DEFAULT", text)
        self.assertIn("app_id tag=bkm (from outputs.opensrp.app_id)", text)

    def test_two_ids_two_tags_idempotent(self):
        strategy = self._strategy(self._project(["bkm", "cdss"]))
        strategy._stamp_package_app_id_tags()
        strategy._stamp_package_app_id_tags()
        self.assertEqual(_app_id_tags(strategy.questionnaires["main"]), ["bkm", "cdss"])
        self.assertEqual(strategy.app_id, "bkm")

    def test_invalid_ids_stop_the_strategy(self):
        from tricc_oo.strategies.output.base_output_strategy import TriccOutputSettingError

        for bad in ("b k", "bkm|x", ["ok", "no/slash"], [True]):
            with self.subTest(bad=bad), self.assertRaisesRegex(
                TriccOutputSettingError, "E_OPENSRP_APP_ID: outputs.opensrp.app_id"
            ):
                self._strategy(self._project(bad))
        os.environ["OPENSRP_APP_ID"] = "a b"
        with self.assertRaisesRegex(TriccOutputSettingError, "E_OPENSRP_APP_ID: OPENSRP_APP_ID"):
            self._strategy(self._project())

    def test_model_keeps_output_settings_as_given(self):
        from tricc_oo.models.project_config import TriccProjectConfig

        for doc, expected in (
            ({}, {}),
            ({"outputs": None}, {}),
            ({"outputs": {"opensrp": None}}, {"opensrp": {}}),
            (
                {"outputs": {"opensrp": {"app_id": "b k"}, "cht": {"x": 1}}},
                {"opensrp": {"app_id": "b k"}, "cht": {"x": 1}},
            ),
        ):
            with self.subTest(doc=doc):
                self.assertEqual(TriccProjectConfig(**doc).outputs, expected)
        self.assertEqual(self._strategy(self._project(None)).app_id_source, None)

    def test_invalid_cli_id_stops_the_build(self):
        from tricc_oo.runner import run_project_build

        with tempfile.TemporaryDirectory() as tmp, self.assertLogs("default", level="CRITICAL") as logs:
            code = run_project_build(
                str(_FEVER_YAML), tmp, cli_input_strategy="YamlStrategy",
                cli_output_strategy="OpenSRPStrategy", cli_app_ids=["a b"],
            )
        self.assertEqual(code, 1)
        self.assertIn("E_OPENSRP_APP_ID: outputs.opensrp.app_id 'a b'", "\n".join(logs.output))

    def test_templates_carry_the_app_id_and_no_server(self):
        strategy = self._strategy(self._project(["bkm", "cdss"]))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            strategy._copy_push_scripts(base)
            example = (base / "env.fhir.example").read_text()
            self.assertIn("\nAPP_ID=bkm,cdss\n", example)
            self.assertEqual((base / ".env").read_text(), example)
            for leaked in ("194.182", "KEYCLOAK_PASSWORD=demo", "KEYCLOAK_USER=demo"):
                self.assertNotIn(leaked, example)
            postman = json.loads((base / "push-to-fhir.postman_environment.json").read_text())
            values = {v["key"]: v["value"] for v in postman["values"]}
            self.assertEqual(values["APP_ID"], "bkm")
            self.assertEqual(values["KEYCLOAK_PASSWORD"], "change-me")

    def test_stale_env_warns(self):
        strategy = self._strategy(self._project("bkm"))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / ".env").write_text('FHIR_BASE_URL=x\nAPP_ID="cdss"\n')
            with self.assertLogs("default", level="WARNING") as logs:
                strategy._copy_push_scripts(base)
            self.assertIn("APP_ID=cdss but the package is tagged for bkm", "\n".join(logs.output))
            self.assertIn('APP_ID="cdss"', (base / ".env").read_text())


class TestPushScriptAppId(_PushScriptCase):
    """Built with --app-id bkm; the push script's environment precedence and RETAG."""

    build_args = ("--app-id", "bkm")

    def _run(self, extra_env, dotenv=None):
        package = self._copy_package()
        if dotenv is not None:
            (package / ".env").write_text(dotenv)
        env = {"SKIP_CQL_COMPILE": "1", "FHIR_RESOURCE_TYPES": "Questionnaire", **extra_env}
        return self._push(package, os.environ["PATH"].split(os.pathsep), env)

    def test_package_tagged_and_env_example(self):
        questionnaires = list((self.package / "questionnaire").glob("*.json"))
        self.assertTrue(questionnaires)
        for path in questionnaires:
            self.assertEqual(_app_id_tags(json.loads(path.read_text())), ["bkm"], path.name)
        self.assertIn("\nAPP_ID=bkm\n", (self.package / "env.fhir.example").read_text())

    def test_environment_wins_over_dotenv(self):
        result, bodies = self._run(
            {"APP_ID": "bkm"},
            dotenv="FHIR_BASE_URL=http://wrong.invalid/fhir\nAPP_ID=cdss\nRETAG=1\n",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("APP_ID=bkm RETAG=1", result.stdout)
        self.assertTrue(bodies)
        self.assertTrue(all(url.startswith("http://fhir.invalid/fhir/") for url in bodies), list(bodies))

    def test_untagged_app_warns(self):
        result, bodies = self._run({"APP_ID": "other"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not tagged for APP_ID=other", result.stderr)
        self.assertIn("package tags: bkm", result.stderr)
        for body in bodies.values():
            self.assertEqual(_app_id_tags(body), ["bkm"])

    def test_retag(self):
        result, bodies = self._run({"APP_ID": "other,cdss", "RETAG": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("not tagged", result.stderr)
        self.assertTrue(bodies)
        for body in bodies.values():
            self.assertEqual(_app_id_tags(body), ["other", "cdss"])

    def test_invalid_app_id_stops(self):
        result, bodies = self._run({"APP_ID": "a b|c"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("E_OPENSRP_APP_ID", result.stderr)
        self.assertEqual(bodies, {})


if __name__ == "__main__":
    unittest.main()
