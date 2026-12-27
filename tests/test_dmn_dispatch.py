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
    ActivityFile,
    TriccSegmentError,
    bind_dispatch_inputs,
    check_targets,
    exclusive_conditions,
    merge_activities,
    plan_segments,
    resolve_dispatch,
    resolve_entry,
    scan_activity_files,
    segment_pages_yaml,
)
from tricc_oo.converters.static_functions import (
    STATIC_FUNCTIONS,
    StaticContext,
    TriccStaticError,
    contains_static_call,
    fold_expression,
    fold_text,
)
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.converters.segments.pages import RELEVANCE_KEY, decode_operation
from tricc_oo.models.base import TriccNull, TriccOperation, TriccOperator, TriccReference, TriccStatic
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


def _canonical(expr):
    """``expr`` without parentheses, the operands of ``and`` / ``or`` in one order (the CQL parser orders
    them), so that two equivalent conditions compare equal."""
    if isinstance(expr, TriccOperation):
        if expr.operator == TriccOperator.PARENTHESIS:
            return _canonical(expr.reference[0])
        operands = [_canonical(r) for r in expr.reference]
        if expr.operator in (TriccOperator.AND, TriccOperator.OR):
            operands.sort(key=repr)
        return TriccOperation(expr.operator, operands)
    return expr


def cql(text):
    """A CQL condition as the operation a dispatch condition holds (:func:`_canonical`)."""
    return _canonical(transform_cql_to_operation(text))


def same(condition, text):
    """Whether a dispatch condition (an operation) is the CQL condition ``text``."""
    return _canonical(condition) == cql(text)


def statement(package: str) -> ResolvedStatement:
    return resolve_statement(f"@tricc/capabilities-{package}", STATEMENTS)


#: the binding of a table input to the output key (feature/20261224-dmn-dispatch.md, 2026-12-27)
BY_OUTPUT = {"outputStrategy": "OutputStrategy()"}


def table(rules, inputs=({"name": "outputStrategy", "type": "string"},), **extra):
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
            "id": "variant", "hit_policy": "unique", "inputs": [{"name": "outputStrategy", "type": "string"}],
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
        assert [(t.rule_target(r), t.rule_args(r)) for r in t.rules] == [
            ("registration", {"site": "'chw'"}), ("registration-fhir", {"site": "'hf'"}),
        ]
        assert (t.rule_target(["-"]), t.rule_args(["-"])) == (None, {"site": None})  # a short row
        rows = resolve_dispatch(t, ["OutputStrategy()"], ctx(), "here")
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
        entry = {"process": "registration", "dispatch": "registration_variant", "inputs": dict(BY_OUTPUT)}
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_KIND"):
            plan_segments(intervention([entry]), activities(), {t.id: t}, ctx(), False)

    @pytest.mark.parametrize("cell", ["", "-", "null", None])
    def test_empty_dash_or_null_target_calls_nothing(self, cell):
        # C9: an empty cell, null or - in an activity column is null (nothing called)
        t = read_table(yaml.safe_dump({
            "id": "v", "on_no_match": "skip", "inputs": [], "outputs": [{"name": "target", "type": "activity"}],
            "rules": [[cell]],
        }), "v.yaml")
        rows = resolve_dispatch(t, [], ctx(), "here")
        assert [r.target for r in rows] == [None]

    @pytest.mark.parametrize("cell", ["", "-", "null", None])
    def test_a_null_target_builds_no_segment(self, cell):
        t = table([["-", cell]])
        plan = plan_segments(intervention([{"process": "registration", "dispatch": "variant",
                                            "inputs": dict(BY_OUTPUT)}]), activities(), {t.id: t}, ctx(), False)
        assert plan.pages == []

    def test_a_target_names_an_activity_by_id_only(self, tmp_path):
        # C9: a block's name is no target id
        block = tmp_path / "block.yaml"
        block.write_text(yaml.safe_dump({
            "id": "blk-id", "nodes": [{"id": "b", "type": "block_start", "name": "blk_name"}], "edges": [],
        }))
        acts = {**activities(), **scan_activity_files([("YamlStrategy", [str(block)])])}
        entry = {"process": "registration", "dispatch": "variant", "inputs": dict(BY_OUTPUT)}
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_TARGET_UNKNOWN"):
            plan_segments(intervention([entry]), acts, {"variant": table([["-", "blk_name"]])}, ctx(), False)
        plan = plan_segments(intervention([entry]), acts, {"variant": table([["-", "blk-id"]])}, ctx(), False)
        assert [p.activity for p in plan.pages] == ["blk-id"]

    def test_hit_policy_collect(self):
        # C13
        for policy in ("collect", "rule_order"):
            with pytest.raises(DecisionTableError, match="E_DISPATCH_HIT_POLICY"):
                table([["'cht'", "registration"]], hit_policy=policy)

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
            {"name": "outputStrategy", "type": "string"},
        ],
    )

    def test_by_name(self):
        bound = bind_dispatch_inputs(self.T, {"outputStrategy": "OutputStrategy()", "registry": "true"}, "here")
        assert bound == ["true", "OutputStrategy()"]

    def test_names_are_case_sensitive(self):
        # C11
        with pytest.raises(TriccSegmentError, match="E_CALL_ARG_UNKNOWN"):
            bind_dispatch_inputs(self.T, {"OUTPUTSTRATEGY": "OutputStrategy()"}, "here")

    def test_unbound_input_reads_its_concept(self):
        assert bind_dispatch_inputs(self.T, dict(BY_OUTPUT), "here")[0] == '"has_registry"'

    def test_unbound_input_without_concept_is_an_error(self):
        # C7
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_INPUT_UNBOUND") as raised:
            bind_dispatch_inputs(self.T, {"registry": "true"}, "here")
        assert "'outputStrategy'" in str(raised.value) and "'variant'" in str(raised.value)

    def test_explicit_null_is_a_bound_null(self):
        # C7: inputs: {output: null}
        assert bind_dispatch_inputs(self.T, {"outputStrategy": None}, "here")[1] == "null"

    def test_unknown_name(self):
        with pytest.raises(TriccSegmentError, match="E_CALL_ARG_UNKNOWN"):
            bind_dispatch_inputs(self.T, {"outptuStrategy": "OutputStrategy()"}, "here")


# ---------------------------------------------------------------- shared with the decision tables (PR #208)


class TestSharedEvaluation:
    """A dispatch table is evaluated by the regular decision-table code (``possible_rows``)."""

    T = table(
        [["true", "-", "symptoms-child"], ["-", "> 20", "weight-measurement"], ["-", "-", "null"]],
        inputs=[{"name": "danger", "type": "boolean"}, {"name": "weight", "type": "decimal"}],
    )

    def test_row_conditions_are_those_of_a_dmn_call(self):
        from tricc_oo.converters.decision_table import possible_rows

        inputs = {"danger": '"danger_sign"', "weight": '"weight_kg"'}
        rows = resolve_dispatch(self.T, bind_dispatch_inputs(self.T, inputs, "here"), ctx(), "here")
        expected = possible_rows(self.T, [TriccReference("danger_sign"), TriccReference("weight_kg")])
        assert [(r.row, r.condition) for r in rows] == [(e.index, e.condition) for e in expected]
        assert [r.target for r in rows] == ["symptoms-child", "weight-measurement", None]

    def test_an_integer_input_is_read_rounded_down_as_in_a_dmn_call(self):
        t = table([["> 2", "a"]], inputs=[{"name": "age", "type": "integer", "concept": "age"}])
        (row,) = resolve_dispatch(t, ['"age"'], ctx(), "here")
        assert row.condition == TriccOperation(
            TriccOperator.MORE, [TriccOperation(TriccOperator.FLOOR, [TriccReference("age")]), TriccStatic(value=2)])

    def test_a_folded_input_drops_the_rows_it_fails(self):
        rows = resolve_dispatch(self.T, ["false", "25"], ctx(), "here")
        assert [(r.target, r.condition) for r in rows] == [("weight-measurement", None)]

    def test_exclusive_conditions_are_operations(self):
        rows = resolve_dispatch(self.T, ['"danger_sign"', '"weight_kg"'], ctx(), "here")
        first, second, third = exclusive_conditions(rows, "first")
        assert first == rows[0].condition
        assert same(second, '("weight_kg" > 20) and not Coalesce(("danger_sign" = true), false)')
        assert third.operator == TriccOperator.AND and len(third.reference) == 2
        assert exclusive_conditions(rows, "unique") == [r.condition for r in rows]

    def test_binding_matches_the_case_of_a_name_only_for_dispatch(self):
        from tricc_oo.converters.call_binding import CallError, bind_arguments

        assert bind_arguments("f", ["outputStrategy"], [], [("E_CALL_ARG_UNKNOWN", "OUTPUTSTRATEGY", 1)]) == [1]
        with pytest.raises(CallError, match="E_CALL_ARG_UNKNOWN"):
            bind_arguments("f", ["outputStrategy"], [], [("E_CALL_ARG_UNKNOWN", "OUTPUTSTRATEGY", 1)], exact=True)


class TestRelevanceData:
    """A segment start's relevance is written as an operation tree and read back as it is."""

    @pytest.mark.parametrize("text", [
        '("danger_sign" = true) and not Coalesce(("weight_kg" > 20.5), false)',
        '"age" is null or "sex" in {\'f\', \'m\'}',
        'Floor("age") >= 2 and "weight" < 3',
        'not ("flag" is true) or null',
    ])
    def test_round_trip(self, text):
        from tricc_oo.converters.segments.pages import encode_operation

        expr = transform_cql_to_operation(text)
        data = encode_operation(expr)
        assert yaml.safe_load(yaml.safe_dump(data)) == data
        assert decode_operation(yaml.safe_load(yaml.safe_dump(data))) == expr

    def test_quantity_and_stored_data(self):
        from tricc_oo.converters.segments.pages import encode_operation
        from tricc_oo.models.base import TriccQuantity

        expr = TriccOperation(TriccOperator.LESS, [TriccReference("weight"), TriccQuantity(3, "kg")])
        expr.retrieves_stored_data = True
        back = decode_operation(encode_operation(expr))
        assert back == expr and back.retrieves_stored_data and back.reference[1].unit == "kg"

    def test_read_by_yaml_strategy_as_the_start_relevance(self, tmp_path):
        from tricc_oo.converters.segments.pages import SegmentPage
        from tricc_oo.strategies.input.yaml import YamlStrategy

        condition = cql('("danger_sign" = true) and not Coalesce(("weight_kg" > 20), false)')
        page = SegmentPage(id="child__400_x", number=400, process="history-and-physical", activity="a",
                           relevance=condition)
        path = tmp_path / "child.segments.yaml"
        path.write_text(segment_pages_yaml([page]), encoding="utf-8")
        strategy = YamlStrategy([str(path)])
        project = strategy.new_project(TriccProjectConfig(title="t"), None)
        strategy.load([path.read_text(encoding="utf-8")], str(tmp_path), project)
        (activity,) = [a for a in project.pages.values() if a.id == "child__400_x"]
        assert activity.root.relevance == condition


# ---------------------------------------------------------------- per-row arguments (§2.2)


class TestRowArgs:
    SEX = ({"name": "sex", "type": "string", "concept": "sex"},)
    OUTS = [{"name": "target", "type": "activity"}, {"name": "args.site", "type": "string"}]

    def resolve(self, rules, runtime=True, inputs=SEX, entry_inputs=None, **extra):
        t = table(rules, inputs=inputs, outputs=self.OUTS, **{"hit_policy": "unique", **extra})
        return resolve_entry(t, entry_inputs or {}, ctx(), runtime)

    def test_one_activity_with_different_args_is_two_targets_told_apart_by_row(self):
        two = self.resolve([["'f'", "reg", "A"], ["'m'", "reg", "B"]])
        assert two.kind == "switch"
        assert [(t.target, t.args, t.row) for t in two.targets] == [
            ("reg", {"site": "A"}, 1), ("reg", {"site": "B"}, 2),
        ]
        assert two.expected() == {"kind": "switch", "targets": ["reg", "reg"], "rows": [1, 2]}

    def test_without_runtime_dispatch_every_args_set_is_inlined(self):
        # 2026-12-27: inline, not the first row: a target per set of arguments, each under its row condition
        got = self.resolve([["'f'", "reg", "A"], ["'m'", "reg", "B"]], runtime=False)
        assert (got.kind, [(t.target, t.args, t.row) for t in got.targets]) == (
            "inline", [("reg", {"site": "A"}, 1), ("reg", {"site": "B"}, 2)])
        assert [_canonical(t.condition) for t in got.targets] == [cql("""("sex") = 'f'"""), cql("""("sex") = 'm'""")]

    def test_a_row_without_the_argument_is_its_own_target(self):
        got = self.resolve([["'f'", "reg", "A"], ["'m'", "other", "B"], ["'x'", "reg", ""], ["'y'", "reg", "A"]])
        assert [(t.target, t.args, t.row) for t in got.targets] == [
            ("reg", {"site": "A"}, 1), ("other", {"site": "B"}, None), ("reg", {}, 3),
        ]
        assert same(got.targets[0].condition, """((("sex") = 'f')) or ((("sex") = 'y'))""")

    def test_same_args_and_one_target_per_args_are_fine(self):
        same = self.resolve([["'f'", "reg", "A"], ["'m'", "reg", "A"]])
        assert [(t.target, t.args) for t in same.targets] == [("reg", {"site": "A"})]
        two = self.resolve([["'f'", "reg", "A"], ["'m'", "reg-2", "B"]])
        assert [(t.target, t.args) for t in two.targets] == [("reg", {"site": "A"}), ("reg-2", {"site": "B"})]

    @pytest.mark.parametrize("cell", ["0.0000001", "0.00001234", "2.5", "3.0", "-1.25", "100000000000000000000.0"])
    def test_a_decimal_is_tested_as_its_number(self, cell):
        # the condition is an operation (the regular decision-table code), never CQL text: no literal to write
        t = table([[f"> {cell}", "reg", "A"]], inputs=({"name": "dose", "type": "decimal", "concept": "dose"},),
                  outputs=self.OUTS)
        condition = resolve_entry(t, {}, ctx(), True).targets[0].condition
        assert condition.operator == TriccOperator.MORE
        assert condition.reference[0] == TriccReference("dose")
        assert condition.reference[1].value == float(cell)

    def test_a_choice_folded_at_export_takes_the_args_of_its_row(self):
        rules = [["'fhir'", "reg", "A"], ["'cht'", "reg", "B"]]
        one = self.resolve(rules, inputs=({"name": "outputStrategy", "type": "string"},),
                           entry_inputs=dict(BY_OUTPUT))
        assert (one.kind, one.targets[0].args) == ("static", {"site": "B"})

    @pytest.mark.parametrize("cell", ["", "-", "null", " - ", None])
    def test_an_empty_args_cell_gives_no_argument(self, cell):
        # the check and the resolution read the cell alike: reg declares no site, and none is sent
        t = table([["'f'", "reg", cell], ["'m'", "other", "B"]], inputs=self.SEX, outputs=self.OUTS,
                  hit_policy="unique")
        acts = {"reg": ActivityFile("reg", "x", "YamlStrategy"),
                "other": ActivityFile("other", "x", "YamlStrategy", params=["site"])}
        check_targets(t, acts, "here")
        targets = resolve_entry(t, {}, ctx(), True).targets
        assert [(x.target, x.args) for x in targets] == [("reg", {}), ("other", {"site": "B"})]

    def test_an_empty_args_cell_keeps_the_argument_of_the_entry(self):
        t = table([["-", "weight-measurement", "-"]], id="v", outputs=self.OUTS)
        entry = {"process": "triage", "dispatch": "v", "inputs": dict(BY_OUTPUT), "args": {"site": "north"}}
        plan = plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False)
        assert plan.pages[0].args == {"site": "north"}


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
        assert fold_text("OutputStrategy()", ctx(strategy, package)) == TriccStatic(value=key)

    def test_output_without_statement_uses_the_builtin_key(self):
        assert fold_text("OutputStrategy()", ctx("XLSFormCHTHFStrategy", None)).value == "cht_hf"

    def test_each_builtin_strategy_declares_the_key_of_its_statement(self):
        from tricc_oo.converters.capabilities import declared_statement, registered_output_key
        from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

        names = {name for name, cls in OUTPUT_STRATEGIES.items() if cls.__module__.startswith("tricc_oo.")}
        assert names >= {"XLSFormStrategy", "FHIRStrategy", "OpenSRPStrategy", "XLSFormCHTHFStrategy"}
        for name in names:
            built_in = declared_statement(name)
            assert built_in is not None, f"{name} declares no statement"
            assert registered_output_key(name) == built_in.options["key"], name

    def test_output_of_a_plugin_strategy_without_statement(self, monkeypatch):
        from tricc_oo.strategies.output.base_output_strategy import BaseOutPutStrategy
        from tricc_oo.strategies.output.capabilities import Capabilities
        from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

        class MyPluginStrategy(BaseOutPutStrategy):
            capabilities = Capabilities(key="mine", description="A plugin output.")

        class MyOtherStrategy(MyPluginStrategy):  # does not take its parent's key
            pass

        monkeypatch.setitem(OUTPUT_STRATEGIES, "MyPluginStrategy", MyPluginStrategy)
        monkeypatch.setitem(OUTPUT_STRATEGIES, "MyOtherStrategy", MyOtherStrategy)
        assert fold_text("OutputStrategy()", ctx("MyPluginStrategy", None)).value == "mine"
        assert fold_text("OutputOption('x')", ctx("MyPluginStrategy", None, {"mine": {"x": 1}})).value == 1
        assert fold_text("OutputStrategy()", ctx("MyOtherStrategy", None)).value == "MyOtherStrategy"
        # a plugin's declaration is its statement (2026-12-27): HasCapability() folds without a project statement
        assert fold_text("HasCapability('repeat')", ctx("MyPluginStrategy", None)).value is False
        with pytest.raises(TriccStaticError, match="E_STATIC_UNRESOLVED"):
            fold_text("HasCapability('repeat')", ctx("MyOtherStrategy", None))
        assert fold_text("OutputStrategy()", ctx("UnregisteredStrategy", None)).value == "UnregisteredStrategy"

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

    def test_has_capability_without_project_statement_reads_the_builtin_one(self):
        # C14: never unresolved for a known output
        assert fold_text("HasCapability('patient')", ctx("FHIRStrategy", None)).value is True
        assert fold_text("HasCapability('runtime_segment_dispatch')", ctx("OpenSRPStrategy", None)).value is True
        assert fold_text("HasCapability('runtime_segment_dispatch')", ctx("XLSFormCHTStrategy", None)).value is False
        assert fold_text("OutputOption('app_id')", ctx("OpenSRPStrategy", None)).value == "cdss"

    def test_has_capability_for_an_unknown_output(self):
        with pytest.raises(TriccStaticError, match="E_STATIC_UNRESOLVED"):
            fold_text("HasCapability('patient')", ctx("MyPluginStrategy", None))

    def test_builtin_statements_are_the_capabilities_packages(self):
        import json

        from tricc_oo.strategies.output.statements import BUILTIN_DIR as BUILTIN_STATEMENTS_DIR

        for path in glob.glob(os.path.join(CAPABILITIES, "*", "statement.json")):
            name = os.path.basename(os.path.dirname(path))
            with open(path, encoding="utf-8") as a, open(os.path.join(BUILTIN_STATEMENTS_DIR, f"{name}.json")) as b:
                assert json.load(a) == json.load(b), name

    def test_output_option_default_and_value(self):
        assert fold_text("OutputOption('app_id')", ctx("OpenSRPStrategy", "opensrp")).value == "cdss"
        set_ = ctx("OpenSRPStrategy", "opensrp", {"opensrp": {"app_id": "bkm"}})
        assert fold_text("OutputOption('app_id')", set_).value == "bkm"
        assert isinstance(fold_text("OutputOption('nope')", set_), TriccNull)

    def test_argument_must_be_a_literal(self):
        with pytest.raises(TriccStaticError, match="E_STATIC_UNRESOLVED"):
            fold_text('HasCapability("some_question")', ctx("FHIRStrategy", "fhir"))

    def test_folded_in_an_ordinary_condition(self):
        expr = transform_cql_to_operation("OutputStrategy() = 'cht' and \"fever\" = true")
        folded = fold_expression(expr, ctx())
        assert isinstance(folded, TriccOperation)
        assert "native" not in repr(folded).lower()
        assert fold_text("OutputStrategy() = 'cht'", ctx()).value is True
        assert fold_text("OutputStrategy() = 'cht'", ctx("FHIRStrategy", "fhir")).value is False

    def test_untouched_without_static_call(self):
        expr = transform_cql_to_operation('"fever" = true')
        assert fold_expression(expr, ctx()) is expr

    def test_in_the_catalogue(self):
        names = {e["name"]: e for e in load_lang_json("functions.json")["functions"]}
        for name in ("OutputStrategy", "HasCapability", "OutputOption"):
            assert names[name]["static"] is True and names[name]["reads"] == "none"
        assert "Output" not in names

    def test_output_strategy(self):
        assert fold_text("OutputStrategy()", ctx("FHIRStrategy", "fhir")).value == "fhir"
        assert fold_text("OutputStrategy() = 'cht'", ctx()).value is True

    def test_output_is_not_a_static_function(self):
        # 2026-12-27: Output() was renamed OutputStrategy(), with no alias: it is an unknown function
        assert "Output" not in STATIC_FUNCTIONS
        expr = transform_cql_to_operation("Output() = 'fhir'")
        assert not contains_static_call(expr)
        assert fold_expression(expr, ctx("FHIRStrategy", "fhir")) is expr

    def test_output_strategy_takes_no_argument(self):
        with pytest.raises(TriccStaticError, match="OutputStrategy\\(\\) takes no argument"):
            fold_text("OutputStrategy('x')", ctx())


# ---------------------------------------------------------------- tricc.yaml (§2.1)


class TestSegmentEntries:
    def test_read(self):
        with open(os.path.join(PROJECT, "tricc.yaml"), encoding="utf-8") as handle:
            config = TriccProjectConfig(**yaml.safe_load(handle))
        child = config.interventions[0]
        assert child.has_segments() and child.activity == []
        assert child.segments[0].dispatch == "registration_variant"
        assert child.segments[0].inputs == dict(BY_OUTPUT)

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
            ("child__300_registration", 300), ("child__301_registration", 301),
            ("child__400_history-and-physical", 400),
        ]

    def test_ids_stable_across_builds(self):
        segments = [{"activity": "registration-2"}, {"activity": "weight-measurement"}]
        assert segment_pages_yaml(self.plan(segments).pages) == segment_pages_yaml(self.plan(segments).pages)

    def test_process_from_the_process_label(self):
        plan = self.plan([{"activity": "weight-measurement"}])
        assert plan.pages[0].process == "history-and-physical"

    def test_old_process_read_as_a_label(self):
        assert activities()["danger-signs"].process_labels() == ["registration"]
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
        assert plan.pages[0].id == "child__100_triage"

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

    REG = {"process": "registration", "dispatch": "registration_variant", "inputs": dict(BY_OUTPUT)}

    def test_dispatch_one_row_per_output(self):
        assert self.plan([self.REG]).pages[0].activity == "registration"
        fhir = self.plan([self.REG], "FHIRStrategy", "fhir", runtime=True)
        assert fhir.pages[0].activity == "registration-fhir" and fhir.pages[0].id == "child__300_registration"
        assert fhir.pages[0].relevance is None
        assert "registration" not in fhir.activities  # left out: not read for that output
        assert any(code == "I_DISPATCH_RESOLVED" and "left out: registration" in msg for code, msg in fhir.messages)

    def test_dispatch_unknown_table(self):
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_TABLE_UNKNOWN"):
            self.plan([{"process": "registration", "dispatch": "nope"}])

    def test_dispatch_unknown_target(self):
        t = table([["'cht'", "registration"], ["-", "registration-fhr"]], id="v")
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_TARGET_UNKNOWN"):
            entry = {"process": "registration", "dispatch": "v", "inputs": dict(BY_OUTPUT)}
            plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False)

    def _one(self, rules, output="XLSFormCHTStrategy", package="xlsform-cht", runtime=False, **extra):
        t = table(rules, id="v", **extra)
        entry = {"process": "registration", "dispatch": "v", "inputs": dict(BY_OUTPUT)}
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

    def test_on_off_without_the_feature(self):
        # C1: one target or nothing is an on / off: its row condition starts the segment in every output
        plan = self.plan([self.WHEN])
        assert [(p.activity, _canonical(p.relevance)) for p in plan.pages] == [
            ("symptoms-child", cql('(("danger_sign") = true)'))]
        page = yaml.safe_load(segment_pages_yaml(plan.pages))
        # written as an operation tree, read back as it is (never parsed as CQL)
        assert "relevance" not in page["nodes"][0]
        assert decode_operation(page["nodes"][0][RELEVANCE_KEY]) == plan.pages[0].relevance

    def test_runtime_rows_with_the_feature(self):
        plan = self.plan([self.WHEN], "FHIRStrategy", "fhir", runtime=True)
        assert [(p.activity, _canonical(p.relevance)) for p in plan.pages] == [
            ("symptoms-child", cql('(("danger_sign") = true)'))]

    def test_several_runtime_targets_are_exclusive_and_report_their_concepts(self):
        t = table(
            [["true", "symptoms-child"], ["-", "weight-measurement"]],
            inputs=[{"name": "danger", "type": "boolean"}], id="v",
        )
        entry = {"process": "history-and-physical", "dispatch": "v", "inputs": {"danger": '"danger_sign"'}}
        plan = plan_segments(intervention([entry]), activities(), {"v": t}, ctx("FHIRStrategy", "fhir"), True,
                             output="FHIRStrategy")
        assert [p.id for p in plan.pages] == [
            "child__400_history-and-physical__symptoms-child", "child__400_history-and-physical__weight-measurement",
        ]
        assert same(plan.pages[0].relevance, '(("danger_sign") = true)')
        assert same(plan.pages[1].relevance, 'not Coalesce((("danger_sign") = true), false)')
        provides = [msg for code, msg in plan.messages if code == "W_DISPATCH_PROVIDES"]
        assert provides and "weight-measurement: cough_days, temperature" in provides[0]
        # without the feature: inline, the same pages and exclusive relevances (2026-12-27)
        inline = plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False, output="XLSFormStrategy")
        assert [(p.id, p.relevance) for p in inline.pages] == [(p.id, p.relevance) for p in plan.pages]
        assert "fever-check" in inline.activities and "weight-measurement" in inline.activities
        assert any(code == "W_DISPATCH_PROVIDES" for code, _ in inline.messages)
        assert not any("not built" in msg for _, msg in inline.messages)
        # the second target page keeps its own instance of what it reaches
        assert [p.instance_scope for p in inline.pages] == [None, 801]
        docs = list(yaml.safe_load_all(segment_pages_yaml(inline.pages)))
        assert "x-tricc-instance-scope" not in docs[0] and docs[1]["x-tricc-instance-scope"] == 801

    def test_two_targets_with_the_same_page_id_are_an_error(self):
        acts = {i: ActivityFile(i, f"{i}.yaml", "YamlStrategy") for i in ("a.b", "a_b", "a-b")}
        entry = {"process": "triage", "dispatch": "v"}

        def plan(second, runtime=True):
            t = table([["true", "a.b"], ["false", second]], id="v", hit_policy="unique",
                      inputs=[{"name": "danger", "type": "boolean", "concept": "danger_sign"}])
            return plan_segments(intervention([entry]), acts, {"v": t}, ctx("FHIRStrategy", "fhir"), runtime)

        with pytest.raises(TriccSegmentError, match="E_SEGMENT_ENTRY.*'a.b' and 'a_b'.*child__100_triage__a_b"):
            plan("a_b")
        assert [p.id for p in plan("a-b").pages] == ["child__100_triage__a_b", "child__100_triage__a-b"]
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_ENTRY"):  # inline builds both pages too
            plan("a_b", runtime=False)

    def test_one_activity_with_different_args_gives_a_page_per_args_with_its_row(self):
        acts = {
            "reg": ActivityFile("reg", "reg.yaml", "YamlStrategy", params=["site"]),
            "other": ActivityFile("other", "other.yaml", "YamlStrategy", params=["site"]),
        }
        t = table([["'f'", "reg", "A"], ["'m'", "reg", "B"], ["'x'", "other", "C"], ["'y'", "reg", "A"]],
                  id="v", hit_policy="unique", inputs=[{"name": "sex", "type": "string", "concept": "sex"}],
                  outputs=[{"name": "target", "type": "activity"}, {"name": "args.site", "type": "string"}])
        entry = {"process": "triage", "dispatch": "v"}
        got = plan_segments(intervention([entry]), acts, {"v": t}, ctx("FHIRStrategy", "fhir"), True)
        assert [(p.id, p.activity, p.args) for p in got.pages] == [
            ("child__100_triage__reg__r1", "reg", {"site": "A"}),  # rows 1 and 4: a copy, one page
            ("child__100_triage__reg__r2", "reg", {"site": "B"}),
            ("child__100_triage__other", "other", {"site": "C"}),
        ]
        assert got.activities == ["reg", "other"]

    def test_first_table_with_several_conditional_rows(self):
        t = table(
            [["true", "-", "symptoms-child"], ["-", "true", "weight-measurement"], ["-", "-", "null"]],
            inputs=[{"name": "danger", "type": "boolean"}, {"name": "heavy", "type": "boolean"}], id="v",
        )
        entry = {"process": "history-and-physical", "dispatch": "v",
                 "inputs": {"danger": '"danger_sign"', "heavy": '"weight_kg" > 20'}}
        plan = plan_segments(intervention([entry]), activities(), {"v": t}, ctx("FHIRStrategy", "fhir"), True)
        assert [(p.activity, _canonical(p.relevance)) for p in plan.pages] == [
            ("symptoms-child", cql('(("danger_sign") = true)')),
            ("weight-measurement",
             cql('(("weight_kg" > 20) = true) and not Coalesce((("danger_sign") = true), false)')),
        ]

    def test_dispatch_target_whose_applicability_is_false_calls_nothing(self, tmp_path):
        # item 6: as for an activity entry, a target whose applicability folds to false is dropped
        path = tmp_path / "only-cht.activity.yaml"
        path.write_text(yaml.safe_dump({
            "id": "only-cht", "labels": ["registration"], "applicability": "OutputStrategy() = 'cht'",
            "nodes": [{"id": "s", "type": "activity_start"}, {"id": "e", "type": "activity_end"}],
            "edges": [{"source": "s", "target": "e"}],
        }))
        acts = {**activities(), **scan_activity_files([("YamlStrategy", [str(path)])])}
        t = decode_table({
            "id": "v", "inputs": [], "outputs": [{"name": "target", "type": "activity"}], "rules": [["only-cht"]],
        }, "v.yaml")
        entry = {"process": "registration", "dispatch": "v"}
        cht = plan_segments(intervention([entry]), acts, {"v": t}, ctx(), False)
        fhir = plan_segments(intervention([entry]), acts, {"v": t}, ctx("FHIRStrategy", "fhir"), True)
        assert [p.activity for p in cht.pages] == ["only-cht"]
        assert fhir.pages == [] and "only-cht" not in fhir.activities
        assert any("only-cht" in msg for code, msg in fhir.messages if code == "I_DISPATCH_RESOLVED")

    def test_args_columns_must_name_a_declared_parameter(self, tmp_path):
        # C12
        path = tmp_path / "site.activity.yaml"
        path.write_text(yaml.safe_dump({
            "id": "site-reg", "labels": ["registration"], "params": [{"name": "site", "type": "string"}],
            "nodes": [{"id": "s", "type": "activity_start"}, {"id": "e", "type": "activity_end"}],
            "edges": [{"source": "s", "target": "e"}],
        }))
        acts = {**activities(), **scan_activity_files([("YamlStrategy", [str(path)])])}
        outputs = [{"name": "target", "type": "activity"}, {"name": "args.site", "type": "string"}]
        entry = {"process": "registration", "dispatch": "v", "inputs": dict(BY_OUTPUT)}
        good = table([["'cht'", "site-reg", "north"], ["-", "registration-fhir", "-"]], id="v", outputs=outputs)
        plan = plan_segments(intervention([entry]), acts, {"v": good}, ctx(), False)
        assert plan.pages[0].args == {"site": "north"}
        bad = table([["'cht'", "site-reg", "north"], ["-", "registration-fhir", "south"]], id="v", outputs=outputs)
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_ARGS.*registration-fhir"):
            plan_segments(intervention([entry]), acts, {"v": bad}, ctx(), False)

    def test_dispatch_without_process_takes_the_label_its_targets_share(self):
        # C6
        t = table([["'cht'", "registration"], ["-", "registration-fhir"]], id="v")
        entry = {"dispatch": "v", "inputs": dict(BY_OUTPUT)}
        assert plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False).pages[0].process == \
            "registration"
        mixed = table([["'cht'", "registration"], ["-", "weight-measurement"]], id="v")
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS"):
            plan_segments(intervention([entry]), activities(), {"v": mixed}, ctx(), False)
        none = table([["'cht'", "fever-check"], ["-", "null"]], id="v")
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS"):
            plan_segments(intervention([entry]), activities(), {"v": none}, ctx(), False)

    @pytest.mark.parametrize("entry,code", [
        ({"activity": "nope"}, "E_SEGMENT_ENTRY.*no activity 'nope' in the project"),
        ({"dispatch": "nope"}, "E_DISPATCH_TABLE_UNKNOWN.*'nope'"),
        ({"dispatch": "v", "inputs": dict(BY_OUTPUT)}, "E_DISPATCH_TARGET_UNKNOWN.*'nope'"),
    ])
    def test_an_unknown_name_is_reported_before_the_missing_process(self, entry, code):
        t = table([["'cht'", "nope"], ["-", "null"]], id="v")
        with pytest.raises(TriccSegmentError, match=code):
            plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False)
        # and before the listed start page that no entry runs
        with pytest.raises(TriccSegmentError, match=code):
            plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False, explicit=["danger-signs"])

    def test_runtime_abstract_is_e_dispatch_kind(self):
        # C10
        t = table([["-", "registration"]], id="v", runtime_abstract="registration-kind")
        entry = {"process": "registration", "dispatch": "v", "inputs": dict(BY_OUTPUT)}
        with pytest.raises(TriccSegmentError, match="E_DISPATCH_KIND"):
            plan_segments(intervention([entry]), activities(), {"v": t}, ctx("FHIRStrategy", "fhir"), True)

    # -------------------------------------------------- custom processes (C2)

    def test_custom_processes_number_entries(self):
        from tricc_oo.visitors.utils import custom_process_numbers

        custom = custom_process_numbers([{"id": "follow-up-visit", "after": "registration"}, {"id": "pre-check"}])
        plan = plan_segments(intervention([
            {"process": "follow-up-visit", "activity": "weight-measurement"},
            {"process": "pre-check", "activity": "fever-check"},
            {"process": "registration", "activity": "registration-2"},
            {"process": "follow-up-visit", "activity": "symptoms-child"},
        ]), activities(), tables(), ctx(), False, custom=custom)
        assert [p.id for p in plan.pages] == [
            "child__310_follow-up-visit", "child__0_pre-check", "child__300_registration",
            "child__311_follow-up-visit",
        ]

    def test_a_custom_process_label(self):
        acts = activities()
        acts["fever-check"].labels = ["follow-up-visit"]
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS"):
            plan_segments(intervention([{"activity": "fever-check"}]), acts, tables(), ctx(), False)
        plan = plan_segments(intervention([{"activity": "fever-check"}]), acts, tables(), ctx(), False,
                             custom={"follow-up-visit": 310})
        assert plan.pages[0].id == "child__310_follow-up-visit"

    def test_main_is_never_a_segment_process(self):
        with pytest.raises(TriccSegmentError, match="E_SEGMENT_PROCESS.*main"):
            self.plan([{"process": "main", "activity": "weight-measurement"}])

    def test_project_config_processes(self):
        config = TriccProjectConfig(processes=[{"id": "follow-up-visit", "after": "registration"}, {"id": "pre"}])
        assert config.process_numbers() == {"follow-up-visit": 310, "pre": 0}
        for bad in ([{"id": "x", "after": "lunch"}], [{"id": "registration"}], [{"id": "main"}],
                    [{"id": "x"}, {"id": "x"}], [{"id": f"p{i}", "after": "triage"} for i in range(10)]):
            with pytest.raises(ValueError, match="E_SEGMENT_PROCESS"):
                TriccProjectConfig(processes=bad)

    # -------------------------------------------------- drawn pages (C3, C4) and duplicates (item 3)

    def test_a_start_page_process_is_the_page_process(self, tmp_path):
        # C3: the process: of a page rooted by start is read as its process, whatever its labels
        path = tmp_path / "drawn.yaml"
        path.write_text(yaml.safe_dump({
            "id": "drawn", "labels": ["triage", "registration"],
            "nodes": [{"id": "s", "type": "start", "process": "registration"}, {"id": "e", "type": "activity_end"}],
            "edges": [{"source": "s", "target": "e"}],
        }))
        acts = {**activities(), **scan_activity_files([("YamlStrategy", [str(path)])])}
        plan = plan_segments(intervention([{"activity": "drawn"}], activity=["drawn"]), acts, {}, ctx(), False,
                             explicit=["drawn"])
        assert plan.pages[0].process == "registration"

    def test_duplicate_activity_ids_are_reported(self, tmp_path):
        a, b = tmp_path / "a", tmp_path / "b"
        for folder in (a, b):
            folder.mkdir()
            (folder / "x.yaml").write_text(yaml.safe_dump({"id": "x", "nodes": [], "edges": []}))
        duplicates = []
        found = scan_activity_files([("YamlStrategy", [str(a / "x.yaml"), str(b / "x.yaml"), str(a / "x.yaml")])],
                                    duplicates)
        assert found["x"].path == str(a / "x.yaml")
        assert [(d.id, d.kept, d.ignored) for d in duplicates] == [("x", str(a / "x.yaml"), str(b / "x.yaml"))]
        assert str(a / "x.yaml") in duplicates[0].message() and str(b / "x.yaml") in duplicates[0].message()
        duplicates = []
        own = scan_activity_files([("YamlStrategy", [str(b / "x.yaml")])], duplicates)
        merged = merge_activities(own, scan_activity_files([("YamlStrategy", [str(a / "x.yaml")])]), duplicates)
        assert merged["x"].path == str(b / "x.yaml") and len(duplicates) == 1

    def test_a_duplicate_pair_is_reported_once(self, tmp_path):
        for name in ("a", "b"):
            (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump({"id": "x", "nodes": [], "edges": []}))
        a, b = str(tmp_path / "a.yaml"), str(tmp_path / "b.yaml")
        duplicates = []
        own = scan_activity_files([("YamlStrategy", [a, b, b])], duplicates)
        merge_activities(own, scan_activity_files([("YamlStrategy", [b, a])], duplicates), duplicates)
        assert [(d.id, d.kept, d.ignored) for d in duplicates] == [("x", a, b)]

    def test_reached_only_from_a_left_out_target_is_not_built(self):
        t = table([["'cht'", "weight-measurement"], ["-", "symptoms-child"]], id="v")
        entry = {"process": "history-and-physical", "dispatch": "v", "inputs": dict(BY_OUTPUT)}
        plan = plan_segments(intervention([entry]), activities(), {"v": t}, ctx(), False, output="cht")
        assert plan.activities == ["weight-measurement"]
        assert any("fever-check" in msg for code, msg in plan.messages if code == "I_DISPATCH_RESOLVED")

    def test_applicability_false_for_the_output_drops_the_segment(self, tmp_path):
        path = tmp_path / "only-fhir.activity.yaml"
        path.write_text(yaml.safe_dump({
            "id": "only-fhir", "labels": ["registration"], "applicability": "OutputStrategy() = 'fhir'",
            "nodes": [{"id": "s", "type": "activity_start"}, {"id": "e", "type": "activity_end"}],
            "edges": [{"source": "s", "target": "e"}],
        }))
        acts = {**activities(), **scan_activity_files([("YamlStrategy", [str(path)])])}
        cht = plan_segments(intervention([{"activity": "only-fhir"}]), acts, {}, ctx(), False)
        fhir = plan_segments(intervention([{"activity": "only-fhir"}]), acts, {}, ctx("FHIRStrategy", "fhir"), True)
        assert cht.pages == [] and [p.activity for p in fhir.pages] == ["only-fhir"]

    @pytest.mark.parametrize(
        "text", ["OutputStrategy() = ", '"weight" as Quantity', 'HasCapability("weight")', "false"])
    def test_an_applicability_that_does_not_fold_keeps_the_segment(self, text):
        # wrong CQL is reported when the activity is read; a false without a static function is the page's own
        acts = activities()
        acts["weight-measurement"].applicability = text
        plan = plan_segments(intervention([{"activity": "weight-measurement"}]), acts, {}, ctx(), False)
        assert [p.activity for p in plan.pages] == ["weight-measurement"]

    def test_a_programming_error_in_the_applicability_is_not_hidden(self, monkeypatch):
        from tricc_oo.converters import static_functions

        def broken(*args, **kwargs):
            raise AttributeError("bug")

        monkeypatch.setattr(static_functions, "fold_expression", broken)
        acts = activities()
        acts["weight-measurement"].applicability = "OutputStrategy() = 'cht'"
        with pytest.raises(AttributeError, match="bug"):
            plan_segments(intervention([{"activity": "weight-measurement"}]), acts, {}, ctx(), False)


# ---------------------------------------------------------------- messages (§5)

CODES = (
    "E_SEGMENT_ENTRY", "E_SEGMENT_PROCESS", "E_SEGMENT_MIXED", "E_SEGMENT_PROCESS_FULL", "E_DISPATCH_TABLE_UNKNOWN",
    "E_DISPATCH_TARGET_UNKNOWN", "E_DISPATCH_TABLE_IN_EXPRESSION", "E_DISPATCH_HIT_POLICY", "E_DISPATCH_NO_MATCH",
    "E_DISPATCH_KIND", "E_DISPATCH_ARGS", "E_STATIC_UNRESOLVED", "E_DISPATCH_NODE_UNSUPPORTED",
    "W_DISPATCH_PROVIDES", "I_DISPATCH_RESOLVED", "E_DISPATCH_INPUT_UNBOUND", "W_ACTIVITY_ID_DUPLICATE",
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

    @pytest.mark.parametrize("process", ["registration", "main", "follow-up-visit"])
    def test_without_segments_a_start_page_keeps_its_process(self, process):
        # C3: as written, whatever its value and its labels; no label is required
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(labels=["triage", "registration"])
        page["nodes"][0]["process"] = process
        _read_labels(page, segments=False)
        assert page["nodes"][0]["process"] == process and "labels" in page and "process" not in page
        bare = self.page()
        bare["nodes"][0]["process"] = process
        _read_labels(bare, segments=False)
        assert bare["nodes"][0]["process"] == process

    def test_a_custom_process_label_on_a_start_page(self):
        from tricc_oo.strategies.input.yaml import _read_labels

        page = self.page(labels=["follow-up-visit"])
        _read_labels(page, segments=False)
        assert "process" not in page
        _read_labels(page, segments=False, custom={"follow-up-visit": 310})
        assert page["process"] == "follow-up-visit"
