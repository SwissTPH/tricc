"""CHT "pause" forms: ``make_breakpoints`` splits a survey and ``get_task_js`` writes the task scaffold."""
import pandas as pd
import pytest

from tricc_oo.visitors.xform_pd import chf_clean_name, get_task_js, get_tasksstrings, make_breakpoints

ROWS = [
    ("begin group", "inputs"),
    ("hidden", "input end"),
    ("calculate", "data_load"),
    ("begin group", "g_a"),
    ("integer", "p.age"),
    ("select_one yn", "fever"),
    ("end group", "g_a"),
    ("begin group", "g_b"),
    ("text", "note"),
    ("end group", "g_b"),
]
FEVER = 5  # the row after which the form pauses


def survey(rows=ROWS):
    return pd.DataFrame(
        {
            "type": [r[0] for r in rows],
            "name": [r[1] for r in rows],
            "label::en": ["l"] * len(rows),
            "calculation": [""] * len(rows),
            "appearance": [""] * len(rows),
        }
    )


class TestMakeBreakpoints:
    def test_answers_before_the_pause_become_hidden_inputs(self):
        out, hidden = make_breakpoints(survey(), FEVER, "e")
        assert hidden == ["p.age", "fever"]
        converted = out[out["name"].isin(hidden)]
        assert set(converted["type"]) == {"hidden"}
        assert set(converted["label::en"]) == {"NO_LABEL"}

    def test_the_part_after_the_pause_is_kept_untouched(self):
        out, _ = make_breakpoints(survey(), FEVER, "e")
        assert list(out["name"][-3:]) == ["g_b", "note", "g_b"]
        assert out.loc[out["name"] == "note", "type"].iloc[0] == "text"

    def test_the_answered_groups_are_not_repeated(self):
        out, _ = make_breakpoints(survey(), FEVER, "e")
        assert "g_a" not in set(out["name"])

    def test_replace_dots_renames_the_hidden_fields(self):
        out, hidden = make_breakpoints(survey(), FEVER, "e", replace_dots=True)
        assert hidden == ["p.age", "fever"]  # the original names, for the task JS
        assert "p_age" in set(out["name"])
        assert "p.age" not in set(out["name"])

    def test_index_is_contiguous(self):
        out, _ = make_breakpoints(survey(), FEVER, "e")
        assert list(out.index) == list(range(len(out)))

    def test_replace_dots_false_keeps_the_values(self):
        """#120: without ``replace_dots`` the frame is not rewritten (``astype(str)``)."""
        df = pd.DataFrame(
            [
                ["begin group", "inputs", "", "", ""],
                ["calculate", "data_load", "", "", ""],
                ["calculate", "input end", "", "", ""],
                ["end group", "", "", "", ""],
                ["begin group", "g1", "", "", ""],
                ["integer", "a.b", "", "", "A"],
                ["calculate", "c", 1, "", ""],
                ["end group", "", "", "", ""],
                ["begin group", "g2", "", "", ""],
                ["text", "d", "", "", "D"],
                ["end group", "", "", "", ""],
            ],
            columns=["type", "name", "calculation", "appearance", "label"],
        )
        out, hidden = make_breakpoints(df, 7, replace_dots=False)
        assert hidden == ["a.b"]
        assert "a.b" in list(out["name"])
        assert out.loc[out["name"] == "c", "calculation"].iloc[0] == 1

    def test_missing_anchor_rows_are_rejected(self):
        no_end = survey([r for r in ROWS if r[1] != "input end"])
        with pytest.raises(ValueError, match="input end"):
            make_breakpoints(no_end, 4, "e")
        no_load = survey([r for r in ROWS if r[1] != "data_load"])
        with pytest.raises(ValueError, match="data_load"):
            make_breakpoints(no_load, 4, "e")


class TestTaskStrings:
    def test_a_dotted_name_uses_the_bracket_form(self):
        assert chf_clean_name("p.age") == '["p.age"]'
        assert chf_clean_name("fever") == "fever"

    def test_remove_dots_replaces_them_with_underscores(self):
        """#120: the ``remove_dots`` keyword shadowed the module function (``True(s)``)."""
        assert chf_clean_name("p.age", remove_dots=True) == "p_age"
        assert chf_clean_name("fever", remove_dots=True) == "fever"

    def test_a_field_in_a_group_keeps_the_separator(self):
        """#120: the groups and the name are joined with ``.`` (not ``inputs.g_afever``)."""
        assert get_tasksstrings(["fever"], survey()) == ["content['fever'] = getField(report, 'inputs.g_a.fever')"]

    def test_a_dotted_field_in_a_group_uses_the_bracket_form(self):
        assert get_tasksstrings(["p.age"], survey()) == [
            """content['p.age'] = getField(report, 'inputs.g_a["p.age"]')"""
        ]

    def test_a_closed_group_is_not_in_the_path(self):
        rows = [("begin group", "g"), ("text", "x"), ("end group", "g"), ("hidden", "afever")]
        assert get_tasksstrings(["afever"], survey(rows)) == ["content['afever'] = getField(report, 'afever')"]

    def test_one_line_per_hidden_field(self):
        lines = get_tasksstrings(["p.age", "fever"], survey())
        assert len(lines) == 2
        assert lines[0].startswith("content['p.age'] = getField(report, '")
        assert '["p.age"]' in lines[0]
        assert lines[1].startswith("content['fever'] = getField(report, '")

    def test_a_field_outside_any_group_has_a_bare_path(self):
        rows = [("integer", "weight"), ("begin group", "g"), ("text", "x"), ("end group", "g")]
        assert get_tasksstrings(["weight"], survey(rows)) == ["content['weight'] = getField(report, 'weight')"]


class TestTaskJs:
    def js(self, **kw):
        return get_task_js("f2", "e", "t", ["f1", "f1b"], ["p.age"], survey(), **kw)

    def test_names_derive_from_the_form_id(self):
        js = self.js()
        assert "const F2_FORMS = ['f1','f1b'];" in js
        assert "const F2_TASK_FORM = 'f2';" in js
        assert "const CASE_DATA = ['p.age'];" in js
        assert "f2Content" in js and "f2AppliesIf" in js and "f2ResolveIf" in js

    def test_default_applies_when_the_pause_test_is_set(self):
        assert 'getField(report, "pause_test") === "1"' in self.js()

    def test_applies_field_wins_over_always_applies(self):
        js = self.js(applies_field="p_go", always_applies=True)
        assert 'return getField(report, "p_go") === "true"' in js
        assert "return true" not in js

    def test_always_applies(self):
        assert "return true" in self.js(always_applies=True)

    def test_dots_flag_is_passed_to_the_extras(self):
        assert "[report], true);" in self.js(repalce_dots=True)
        assert "[report], false);" in self.js()
