"""Intervention segments and dispatch (feature/20261224-dmn-dispatch.md, SwissTPH/tricc#207), phases 1 and 2.

Unit tests of the dispatch tables, the input bindings, the static functions and the segment plan; the
builds of ``tests/data/projects/segments_dispatch`` are in ``test_dmn_dispatch_build.py``.
"""

from __future__ import annotations

import glob
import os

import pytest
import yaml

from tricc_oo.converters.capabilities import ResolvedStatement, resolve_statement
from tricc_oo.converters.lang_data import load_lang_json, message_severity, render_message
from tricc_oo.converters.segments import (
    TriccSegmentError,
    bind_dispatch_inputs,
    plan_segments,
    resolve_dispatch,
    scan_activity_files,
    segment_pages_yaml,
)
from tricc_oo.converters.static_functions import StaticContext, TriccStaticError, fold_expression, fold_text
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.models.base import TriccNull, TriccOperation, TriccStatic
from tricc_oo.models.decision_table import DecisionTableError, decode_table, encode_table, read_table
from tricc_oo.models.project_config import TriccInterventionConfig, TriccProjectConfig

ROOT = os.path.dirname(os.path.dirname(__file__))
PROJECT = os.path.join(ROOT, "tests", "data", "projects", "segments_dispatch")
CAPABILITIES = os.path.join(ROOT, "capabilities")


def _statements():
    import json

    out = {}
    for path in glob.glob(os.path.join(CAPABILITIES, "*", "statement.json")):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        out[data["id"]] = data
    return out


STATEMENTS = _statements()


def statement(package: str) -> ResolvedStatement:
    return resolve_statement(f"@tricc/capabilities-{package}", STATEMENTS)


def table(rules, inputs=({"name": "output", "type": "string"},), **extra):
    doc = {
        "id": extra.pop("id", "variant"),
        "hit_policy": extra.pop("hit_policy", "first"),
        "inputs": list(inputs),
        "outputs": extra.pop("outputs", [{"name": "target", "type": "activity"}]),
        "rules": rules,
        **extra,
    }
    return decode_table(doc, "tables/variant.yaml")


def ctx(strategy="XLSFormCHTStrategy", package="xlsform-cht", outputs=None):
    statements = [statement(package)] if package else []
    return StaticContext.for_output(strategy, statements, outputs or {})


def activities():
    files = sorted(glob.glob(os.path.join(PROJECT, "activities", "*.yaml")))
    return scan_activity_files([("YamlStrategy", files)])


def tables():
    out = {}
    for path in sorted(glob.glob(os.path.join(PROJECT, "tables", "*.yaml"))):
        with open(path, encoding="utf-8") as handle:
            t = read_table(handle.read(), path)
        out[t.id] = t
    return out


def intervention(segments, activity=(), id="child"):
    return TriccInterventionConfig(id=id, title=id, segments=segments, activity=list(activity))


# ---------------------------------------------------------------- tables (§1.1)


class TestDispatchTable:
    def test_activity_column_makes_a_dispatch_table(self):
        t = table([["'cht'", "registration"], ["-", "registration-fhir"]])
        assert t.is_dispatch and t.target_index() == 0
        assert t.on_no_match == "error" and t.runtime_abstract is None

    def test_ordinary_table_is_not_dispatch(self):
        t = table([["'cht'", "x"]], outputs=[{"name": "dose", "type": "string"}])
        assert not t.is_dispatch

    def test_no_inputs_first_row_always_matches(self):
        t = table([["registration"], ["registration-2"]], inputs=())
        rows = resolve_dispatch(t, [], ctx(), "here")
        assert [r.target for r in rows] == ["registration"]

    def test_null_target(self):
        t = table([["'cht'", "registration"], ["-", "null"]])
        rows = resolve_dispatch(t, ["'fhir'"], ctx(), "here")
        assert [r.target for r in rows] == [None]

    def test_on_no_match_values(self):
        assert table([["'cht'", "registration"]], on_no_match="skip").on_no_match == "skip"
        with pytest.raises(DecisionTableError, match="on_no_match"):
            table([["'cht'", "registration"]], on_no_match="never")

    def test_dispatch_fields_only_on_dispatch_tables(self):
        with pytest.raises(DecisionTableError, match="E_DMN_SHAPE"):
            table([["'cht'", "x"]], outputs=[{"name": "dose", "type": "string"}], on_no_match="skip")

    def test_one_activity_column(self):
        with pytest.raises(DecisionTableError, match="E_DMN_SHAPE"):
            table([["'cht'", "a", "b"]],
                  outputs=[{"name": "t1", "type": "activity"}, {"name": "t2", "type": "activity"}])

    def test_hit_policy(self):
        assert table([["'cht'", "registration"]], hit_policy="unique").hit_policy == "unique"
        with pytest.raises(DecisionTableError, match="E_DISPATCH_HIT_POLICY"):
            table([["'cht'", "registration"]], hit_policy="rule_order")

    def test_unique_overlap_is_still_checked(self):
        text = yaml.safe_dump({
            "id": "variant", "hit_policy": "unique", "inputs": [{"name": "output", "type": "string"}],
            "outputs": [{"name": "target", "type": "activity"}], "rules": [["'cht'", "a"], ["-", "b"]],
        })
        with pytest.raises(DecisionTableError, match="E_DMN_OVERLAP"):
            read_table(text, "tables/variant.yaml")

    def test_args_columns(self):
        t = table(
            [["'cht'", "registration", "'chw'"], ["-", "registration-fhir", "'hf'"]],
            outputs=[{"name": "target", "type": "activity"}, {"name": "args.site", "type": "string"}],
        )
        assert t.args_columns() == {"site": 1}
        rows = resolve_dispatch(t, ["Output()"], ctx(), "here")
        assert rows[0].args == {"site": "'chw'"}

    def test_runtime_abstract_parsed_and_args_columns_refused(self):
        assert table([["'cht'", "registration"]], runtime_abstract="registration").runtime_abstract == "registration"
        with pytest.raises(DecisionTableError, match="E_DISPATCH_ARGS"):
            table(
                [["'cht'", "registration", "'chw'"]],
                outputs=[{"name": "target", "type": "activity"}, {"name": "args.site", "type": "string"}],
                runtime_abstract="registration",
            )

    def test_runtime_abstract_not_an_abstract_block(self):
        t = table([["'cht'", "registration"]], id="registration_variant", runtime_abstract="registration")
        entry = {"process": "registration", "dispatch": "registration_variant", "inputs": {"output": "Output()"}}
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_KIND"):
            plan_segments(intervention([entry]), activities(), {t.id: t}, ctx(), False)

    def test_activity_column_cell_needs_an_id(self):
        with pytest.raises(DecisionTableError, match="E_DMN_TYPE"):
            read_table(yaml.safe_dump({
                "id": "v", "inputs": [], "outputs": [{"name": "target", "type": "activity"}], "rules": [["-"]],
            }), "v.yaml")

    def test_encode_keeps_the_dispatch_fields(self):
        t = table([["'cht'", "registration"]], on_no_match="skip")
        again = decode_table(yaml.safe_load(encode_table(t)), "again")
        assert again.on_no_match == "skip" and again.is_dispatch

    def test_dmn_on_a_dispatch_table(self):
        from tricc_oo.converters.decision_table import bind_table_call

        t = table([["'cht'", "registration"]], id="registration_variant")
        with pytest.raises(DecisionTableError, match="E_DISPATCH_TABLE_IN_EXPRESSION"):
            bind_table_call("DMN", [TriccStatic(value="registration_variant"), TriccStatic(value="cht")],
                            {t.id: t}, {})


# ---------------------------------------------------------------- bindings (§1.2)


class TestBindings:
    T = table(
        [["true", "'cht'", "registration"], ["-", "-", "registration-fhir"]],
        inputs=[
            {"name": "registry", "type": "boolean", "concept": "has_registry"},
            {"name": "output", "type": "string"},
        ],
    )

    def test_by_name(self):
        assert bind_dispatch_inputs(self.T, {"output": "Output()", "registry": "true"}, "here") == ["true", "Output()"]

    def test_name_case_insensitive(self):
        assert bind_dispatch_inputs(self.T, {"OUTPUT": "Output()"}, "here")[1] == "Output()"

    def test_unbound_input_reads_its_concept(self):
        assert bind_dispatch_inputs(self.T, {"output": "Output()"}, "here")[0] == '"has_registry"'

    def test_unbound_input_without_concept_has_no_value(self, caplog):
        assert bind_dispatch_inputs(self.T, {"registry": "true"}, "here")[1] == "null"
        assert "W_PARAM_NO_VALUE" in caplog.text

    def test_unknown_name(self):
        with pytest.raises(TriccSegmentError, match="E_CALL_ARG_UNKNOWN"):
            bind_dispatch_inputs(self.T, {"outptu": "Output()"}, "here")


# ---------------------------------------------------------------- static functions (§1.3)


class TestStaticFunctions:
    @pytest.mark.parametrize("strategy,package,key", [
        ("XLSFormStrategy", "xlsform", "xlsform"),
        ("XLSFormCHTStrategy", "xlsform-cht", "cht"),
        ("XLSFormCHTHFStrategy", "xlsform-cht-hf", "cht_hf"),
        ("FHIRStrategy", "fhir", "fhir"),
        ("OpenSRPStrategy", "opensrp", "opensrp"),
    ])
    def test_output_per_statement(self, strategy, package, key):
        assert fold_text("Output()", ctx(strategy, package)) == TriccStatic(value=key)

    def test_output_without_statement_uses_the_builtin_key(self):
        assert fold_text("Output()", ctx("XLSFormCHTHFStrategy", None)).value == "cht_hf"

    def test_has_capability_features_and_contexts(self):
        fhir = ctx("FHIRStrategy", "fhir")
        assert fold_text("HasCapability('runtime_segment_dispatch')", fhir).value is True
        assert fold_text("HasCapability('patient')", fhir).value is True  # a retrieval context
        assert fold_text("HasCapability('nope')", fhir).value is False

    def test_has_capability_through_extends(self):
        # CHT HF extends CHT: what CHT declares is inherited; OpenSRP inherits FHIR's feature
        hf, cht = statement("xlsform-cht-hf"), statement("xlsform-cht")
        assert hf.features >= cht.features
        assert fold_text("HasCapability('runtime_segment_dispatch')", ctx("OpenSRPStrategy", "opensrp")).value is True
        hf_ctx = ctx("XLSFormCHTHFStrategy", "xlsform-cht-hf")
        assert fold_text("HasCapability('runtime_segment_dispatch')", hf_ctx).value is False

    def test_has_capability_without_statement(self):
        with pytest.raises(TriccStaticError, match="E_STATIC_UNRESOLVED"):
            fold_text("HasCapability('patient')", ctx("FHIRStrategy", None))

    def test_output_option_default_and_value(self):
        assert fold_text("OutputOption('app_id')", ctx("OpenSRPStrategy", "opensrp")).value == "cdss"
        set_ = ctx("OpenSRPStrategy", "opensrp", {"opensrp": {"app_id": "bkm"}})
        assert fold_text("OutputOption('app_id')", set_).value == "bkm"
        assert isinstance(fold_text("OutputOption('nope')", set_), TriccNull)

    def test_argument_must_be_a_literal(self):
        with pytest.raises(TriccStaticError, match="E_STATIC_UNRESOLVED"):
            fold_text('HasCapability("some_question")', ctx("FHIRStrategy", "fhir"))

    def test_folded_in_an_ordinary_condition(self):
        expr = transform_cql_to_operation("Output() = 'cht' and \"fever\" = true")
        folded = fold_expression(expr, ctx())
        assert isinstance(folded, TriccOperation)
        assert "native" not in repr(folded).lower()
        assert fold_text("Output() = 'cht'", ctx()).value is True
        assert fold_text("Output() = 'cht'", ctx("FHIRStrategy", "fhir")).value is False

    def test_untouched_without_static_call(self):
        expr = transform_cql_to_operation('"fever" = true')
        assert fold_expression(expr, ctx()) is expr

    def test_in_the_catalogue(self):
        names = {e["name"]: e for e in load_lang_json("functions.json")["functions"]}
        for name in ("Output", "HasCapability", "OutputOption"):
            assert names[name]["static"] is True and names[name]["reads"] == "none"


# ---------------------------------------------------------------- tricc.yaml (§2.1)


class TestSegmentEntries:
    def test_read(self):
        with open(os.path.join(PROJECT, "tricc.yaml"), encoding="utf-8") as handle:
            config = TriccProjectConfig(**yaml.safe_load(handle))
        child = config.interventions[0]
        assert child.has_segments() and child.activity == []
        assert child.segments[0].dispatch == "registration_variant"
        assert child.segments[0].inputs == {"output": "Output()"}

    @pytest.mark.parametrize("entry", [
        {"process": "registration", "activity": "a", "applicability": "true"},
        {"process": "registration", "activity": "a", "dispatch": "t"},
        {"process": "registration"},
        {"activity": "a", "inputs": {"x": "1"}},
    ])
    def test_entry_errors(self, entry):
        with pytest.raises(ValueError, match="E_SEGMENT_ENTRY"):
            intervention([entry])

    def test_without_segments_activity_is_required(self):
        with pytest.raises(ValueError, match="activity"):
            TriccInterventionConfig(id="x", title="x", activity=[])


# ---------------------------------------------------------------- the plan (§2.1, §2.2)


class TestSegmentPlan:
    def plan(self, segments, output="XLSFormCHTStrategy", package="xlsform-cht", runtime=False, explicit=()):
        return plan_segments(intervention(segments), activities(), tables(), ctx(output, package), runtime,
                             explicit=list(explicit), output=output)

    def test_numbering_and_ids(self):
        plan = self.plan([
            {"process": "registration", "activity": "registration-2"},
            {"activity": "danger-signs"},
            {"process": "history-and-physical", "activity": "weight-measurement"},
        ])
        assert [(p.id, p.number) for p in plan.pages] == [
            ("child__30_registration", 30), ("child__31_registration", 31),
            ("child__40_history-and-physical", 40),
        ]

    def test_ids_stable_across_builds(self):
        segments = [{"activity": "registration-2"}, {"activity": "weight-measurement"}]
        assert segment_pages_yaml(self.plan(segments).pages) == segment_pages_yaml(self.plan(segments).pages)

    def test_process_from_the_process_label(self):
        plan = self.plan([{"activity": "weight-measurement"}])
        assert plan.pages[0].process == "history-and-physical"

    def test_old_process_read_as_a_label(self):
        assert activities()["danger-signs"].process_labels == ["registration"]
        assert self.plan([{"activity": "danger-signs"}]).pages[0].process == "registration"

    def test_no_process_label(self):
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS"):
            self.plan([{"activity": "fever-check"}])

    def test_several_process_labels(self):
        acts = activities()
        acts["fever-check"].labels = ["registration", "triage"]
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS"):
            plan_segments(intervention([{"activity": "fever-check"}]), acts, tables(), ctx(), False)

    def test_a_label_that_differs_from_the_entry_process_is_fine(self):
        plan = self.plan([{"process": "triage", "activity": "weight-measurement"}])
        assert plan.pages[0].id == "child__10_triage"

    def test_unknown_process(self):
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS"):
            self.plan([{"process": "lunch", "activity": "weight-measurement"}])

    def test_process_full(self):
        assert len(self.plan([{"activity": "weight-measurement"}] * 9).pages) == 9
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS_FULL"):
            self.plan([{"activity": "weight-measurement"}] * 10)

    def test_unknown_activity(self):
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_ENTRY"):
            self.plan([{"process": "triage", "activity": "nope"}])

    def test_mixed(self):
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_MIXED"):
            self.plan([{"activity": "weight-measurement"}], explicit=["danger-signs"])
        # a start page that an entry calls is read as activity_start
        self.plan([{"activity": "danger-signs"}], explicit=["danger-signs"])

    def test_computed_activity_list(self):
        plan = self.plan([{"process": "history-and-physical", "activity": "symptoms-child"}])
        assert plan.activities == ["symptoms-child", "fever-check"]
        plan = self.plan([{"activity": "weight-measurement"}], explicit=["unused"])
        assert plan.activities == ["weight-measurement", "unused"]

    # -------------------------------------------------- dispatch entries

    REG = {"process": "registration", "dispatch": "registration_variant", "inputs": {"output": "Output()"}}

    def test_dispatch_one_row_per_output(self):
        assert self.plan([self.REG]).pages[0].activity == "registration"
        fhir = self.plan([self.REG], "FHIRStrategy", "fhir", runtime=True)
        assert fhir.pages[0].activity == "registration-fhir" and fhir.pages[0].id == "child__30_registration"
        assert fhir.pages[0].relevance is None
        assert "registration" not in fhir.activities  # left out: not read for that output
        assert any(code == "I_DISPATCH_RESOLVED" and "left out: registration" in msg for code, msg in fhir.messages)

    def test_dispatch_unknown_table(self):
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_TABLE_UNKNOWN"):
            self.plan([{"process": "registration", "dispatch": "nope"}])

    def test_dispatch_unknown_target(self):
        t = table([["'cht'", "registration"], ["-", "registration-fhr"]], id="v")
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_TARGET_UNKNOWN"):
            entry = {"process": "registration", "dispatch": "v", "inputs": {"output": "Output()"}}
            plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False)

    def _one(self, rules, output="XLSFormCHTStrategy", package="xlsform-cht", runtime=False, **extra):
        t = table(rules, id="v", **extra)
        entry = {"process": "registration", "dispatch": "v", "inputs": {"output": "Output()"}}
        return plan_segments(intervention([entry]), activities(), {"v": t}, ctx(output, package), runtime,
                             output=output)

    def test_no_row_is_an_error(self):
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_NO_MATCH.*cht"):
            self._one([["'fhir'", "registration-fhir"]])

    def test_no_row_skip(self):
        plan = self._one([["'fhir'", "registration-fhir"]], on_no_match="skip")
        assert plan.pages == [] and "registration-fhir" not in plan.activities

    def test_null_target_drops_the_entry(self):
        plan = self._one([["'cht'", "null"], ["-", "registration-fhir"]])
        assert plan.pages == []

    def test_first_vs_unique(self):
        first = self._one([["'cht', 'cht_hf'", "registration"], ["'cht'", "registration-2"]])
        assert first.pages[0].activity == "registration"
        unique = self._one([["'cht'", "registration"], ["'fhir'", "registration-fhir"]], hit_policy="unique")
        assert unique.pages[0].activity == "registration"

    WHEN = {"process": "history-and-physical", "dispatch": "when_danger", "inputs": {"danger": '"danger_sign"'}}

    def test_runtime_rows_without_the_feature(self):
        plan = self.plan([self.WHEN])
        assert [(p.activity, p.relevance) for p in plan.pages] == [("symptoms-child", None)]
        assert any(code == "W_DISPATCH_FIRST" for code, _ in plan.messages)

    def test_runtime_rows_with_the_feature(self):
        plan = self.plan([self.WHEN], "FHIRStrategy", "fhir", runtime=True)
        assert [(p.activity, p.relevance) for p in plan.pages] == [("symptoms-child", '(("danger_sign") = true)')]
        assert not any(code == "W_DISPATCH_FIRST" for code, _ in plan.messages)

    def test_several_runtime_targets_are_exclusive_and_report_their_concepts(self):
        t = table(
            [["true", "symptoms-child"], ["-", "weight-measurement"]],
            inputs=[{"name": "danger", "type": "boolean"}], id="v",
        )
        entry = {"process": "history-and-physical", "dispatch": "v", "inputs": {"danger": '"danger_sign"'}}
        plan = plan_segments(intervention([entry]), activities(), {"v": t}, ctx("FHIRStrategy", "fhir"), True,
                             output="FHIRStrategy")
        assert [p.id for p in plan.pages] == [
            "child__40_history-and-physical__symptoms-child", "child__40_history-and-physical__weight-measurement",
        ]
        assert plan.pages[0].relevance == '(("danger_sign") = true)'
        assert plan.pages[1].relevance == 'not Coalesce((("danger_sign") = true), false)'
        provides = [msg for code, msg in plan.messages if code == "W_DISPATCH_PROVIDES"]
        assert provides and "weight-measurement: cough_days, temperature" in provides[0]
        # without the feature: the first row only
        first = plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False)
        assert [p.activity for p in first.pages] == ["symptoms-child"]

    def test_reached_only_from_a_left_out_target_is_not_built(self):
        t = table([["'cht'", "weight-measurement"], ["-", "symptoms-child"]], id="v")
        entry = {"process": "history-and-physical", "dispatch": "v", "inputs": {"output": "Output()"}}
        plan = plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False, output="cht")
        assert plan.activities == ["weight-measurement"]
        assert any("fever-check" in msg for code, msg in plan.messages if code == "I_DISPATCH_RESOLVED")

    def test_applicability_false_for_the_output_drops_the_segment(self, tmp_path):
        path = tmp_path / "only-fhir.activity.yaml"
        path.write_text(yaml.safe_dump({
            "id": "only-fhir", "labels": ["registration"], "applicability": "Output() = 'fhir'",
            "nodes": [{"id": "s", "type": "activity_start"}, {"id": "e", "type": "activity_end"}],
            "edges": [{"source": "s", "target": "e"}],
        }))
        acts = {**activities(), **scan_activity_files([("YamlStrategy", [str(path)])])}
        cht = plan_segments(intervention([{"activity": "only-fhir"}]), acts, {}, ctx(), False)
        fhir = plan_segments(intervention([{"activity": "only-fhir"}]), acts, {}, ctx("FHIRStrategy", "fhir"), True)
        assert cht.pages == [] and [p.activity for p in fhir.pages] == ["only-fhir"]


# ---------------------------------------------------------------- messages (§5)

CODES = (
    "E_SEGMENT_ENTRY", "E_SEGMENT_PROCESS", "E_SEGMENT_MIXED", "E_SEGMENT_PROCESS_FULL", "E_DISPATCH_TABLE_UNKNOWN",
    "E_DISPATCH_TARGET_UNKNOWN", "E_DISPATCH_TABLE_IN_EXPRESSION", "E_DISPATCH_HIT_POLICY", "E_DISPATCH_NO_MATCH",
    "E_DISPATCH_KIND", "E_DISPATCH_ARGS", "E_STATIC_UNRESOLVED", "E_DISPATCH_NODE_UNSUPPORTED", "W_DISPATCH_FIRST",
    "W_DISPATCH_PROVIDES", "I_DISPATCH_RESOLVED",
)


@pytest.mark.parametrize("surface", ["export", "editor"])
@pytest.mark.parametrize("code", CODES)
def test_messages_have_cases_for_both_surfaces(code, surface):
    cases = [c for c in load_lang_json("errors.json")["message_cases"]
             if c["code"] == code and c["surface"] == surface]
    assert cases
    for case in cases:
        assert render_message(code, surface, case["hints"], **case["values"]) == case["rendered"]
    assert message_severity(code) == {"E": "error", "W": "warning", "I": "info"}[code[0]]


# ---------------------------------------------------------------- labels in the YAML input (§2.1)


class TestLabels:
    def page(self, root="start", **extra):
        return {"id": "p", "nodes": [{"id": "s", "type": root}, {"id": "e", "type": "activity_end"}], **extra}

    def test_without_segments_a_start_page_takes_its_process_label(self):
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(labels=["registration", "child"])
        _read_labels(page, segments=False)
        assert page["process"] == "registration"

    def test_without_segments_no_label_stays_main(self):
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(labels=["child"])
        _read_labels(page, segments=False)
        assert "process" not in page

    def test_a_label_never_makes_a_called_activity_a_segment(self):
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(root="activity_start", labels=["registration"])
        _read_labels(page, segments=False)
        assert "process" not in page

    def test_several_process_labels_on_a_start_page(self):
        from tricc_oo.strategies.input.yaml import _read_labels

        with pytest.raises(ValueError, match="E_SEGMENT_PROCESS"):
            _read_labels(self.page(labels=["registration", "triage"]), segments=False)

    def test_with_segments_start_and_old_process_become_activity_start_and_label(self):
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(process="registration", labels=["child"])
        page["nodes"][0]["process"] = "registration"
        _read_labels(page, segments=True)
        assert page["labels"] == ["child", "registration"] and "process" not in page
        assert page["nodes"][0] == {"id": "s", "type": "activity_start"}

    def test_segment_pages_keep_their_start(self):
        from tricc_oo.converters.segments import SEGMENT_MARK
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(process="registration", **{SEGMENT_MARK: True})
        _read_labels(page, segments=True)
        assert page["nodes"][0]["type"] == "start" and page["process"] == "registration"
