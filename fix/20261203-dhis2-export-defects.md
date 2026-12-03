# Bug: DHIS2 export — inverted show / hide rules, select conditions that never match, notes as data

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Issue**         | #136 |
| **Branch target** | `fix/117-drop-spice-register-dhis2` → `refactor/code-quality` (PR #133) |
| **Scope**         | `DHIS2Strategy` (`tricc_oo/strategies/output/dhis2_form.py`); `models` (`TriccIntervention.parameters`); `base_input_strategy.new_project` |
| **Related**       | #117 (`fix/20261203-drop-spice-register-dhis2.md`: registration, and the appendix that found these defects in the DHIS2 test bed and compared the ways to show notes and help). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The DHIS2 metadata written by `-O DHIS2Strategy` imports and the event form can be filled in
the Capture app, but the form does not behave like the TRICC flow:

- (a) Questions and notes that depend on an answer are hidden exactly when they should show,
  and shown when they should be hidden.
- (b) No condition on a select answer is ever true: the answers are stored as generated codes
  (`tHnsoqUxhir`) that the conditions do not use, and the conditions compare a yes / no answer
  to `true` while the answer is the text "Yes".
- (c) The import rejects one object per calculate that has a relevance ("E4045": a hide action
  points at something that is not a data element).
- (d) A note is an empty, editable text box with the note as its label; whatever is typed is
  stored as data.
- (e) `help` and `hint` are lost.
- (f) The program is assigned to no organisation unit, so nobody can open it before an admin
  assigns it; a question with `required: false` is still compulsory (any `required` value was
  read as true); the yes / no data element has an option set but no `optionSetValue`.

The test bed (DHIS2 2.42.7) also found three more defects while checking the fix:

- (g) A second program with a question of the same name cannot be imported (duplicate key on a
  stage data element), or silently takes over the first program's rule variables.
- (h) A required question that depends on an answer is never hidden: Capture does not hide a
  compulsory field, so it stays on screen with "A value is required".
- (i) Re-importing a program empties its option sets: the selects show "No data found".

### Who is affected

Every DHIS2 deployment of a TRICC project: any form with a condition, a select, a note,
help texts or a calculate.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| A question or note shows when its relevance is true. | It is hidden when the relevance is true. |
| `'wet' in "cough_kind"` and `"has_symptom" = true` are true for those answers. | Never true (generated option codes; the variable gives the option name; yes / no compared to `true`). |
| Every generated object imports. | One object per calculate with a relevance is rejected. |
| A note is text shown to the user, when its condition holds. | An editable `LONG_TEXT` data element. |
| `hint` / `help` are shown next to the question. | Dropped. |
| The program can be assigned to org units from the project; `required: false` is optional. | No org unit; every question compulsory. |
| Two TRICC programs can share a DHIS2 server; re-importing a program updates it. | UID clash between programs; option sets emptied on re-import. |
| A required question behind a condition is hidden until the condition holds, then required. | Always shown and flagged as required. |

### How to reproduce

1. `python tests/build.py -i tests/data/projects/dhis2_export -o out -O DHIS2Strategy`.
2. Import `out/…/dhis2_export_metadata.json` into DHIS2 2.42 (`POST /api/metadata`), assign
   the program to an org unit, open it in Capture (test bed:
   workspace `.bug-analysis/dhis2-testbed/`, README there).
3. Before the fix: weight 35 does not show "Weight checked twice"; answering "Productive" does
   not show "Days with a productive cough"; the "Negative" note is a text box; the weight has
   no (i) help icon.

### Out of scope

- `select_multiple`: exported as a single-value `TEXT` field with an option set, and
  `selected()` on it is still `d2:countIfValue` (a multi-value field, `MULTI_TEXT`, is a
  feature of its own).
- A relevance on an activity (`HIDESECTION`) when the section holds compulsory fields: same
  Capture limit as (h), not reached by the fixtures.
- The stage validation strategy: kept at DHIS2's default (`ON_COMPLETE`), so required fields
  block completing an event, not saving it as active.
- Translations of the DHIS2 texts, tracker programs (with registration), a custom HTML form
  (not recommended: web only, static text, no translations; see the #117 appendix).
- Android Capture was not tested.

---

## Part II — Fix approach

### 1. Root cause

All in `tricc_oo/strategies/output/dhis2_form.py`:

- (a) `generate_relevance` computed `not_clean(relevance)` (the negation) and then wrapped it
  in `!(…)` again; `simplify_expression` removed the `!(!(…))`, so the `HIDEFIELD` condition
  was the relevance itself.
- (c) `generate_relevance` wrote a rule for every node with a relevance or an `expression`,
  calculates included; a calculate has no data element (only a rule variable), so the action's
  `dataElement` was a variable id.
- (b) `generate_base` stored every node name in `concept_map`, options included, and
  `get_option_value` looked option names up there: option codes became generated UIDs, and the
  "is yes / no" check, which ran on those codes, failed for written-out yes / no options. The
  rule variables had no `useCodeForOptionSet`, so they gave the option name. `selected()` was
  `d2:countIfValue(…)`, a count over events, not a test of the current answer.
- (d) `map_tricc_type_to_dhis2_value_type` mapped `note` to `LONG_TEXT`, and `generate_export`
  made a data element of every display node.
- (e) `generate_data_element` never read `hint` / `help`.
- (f) The program payload had no `organisationUnits`, and there was no project setting for it.
  `compulsory` was `bool(node.required)`: true for `TriccStatic(False)` and any operation;
  `optionSetValue` was set for selects except `TriccNodeSelectYesNo`, whatever the option set.
- (g) Stage data elements (`psde_<name>`), rules (`rule_<name>_…`), rule variables
  (`var_<name>`) and sections (`section_<group>`) took their UID from the name alone, and the
  stage from the activity name (the same as the program's).
- (h) A field with a relevance and a static `required` was compulsory on the stage; the
  Capture app ignores `HIDEFIELD` on a compulsory field.
- (i) Options were listed on the option set only; DHIS2 2.42 keeps the link on the option, so
  updating options without `optionSet` unlinked them.

### 2. Fix

Rules the export follows:

1. `HIDEFIELD` / `HIDESECTION` condition = `not_clean(relevance)` serialized once. Rules are
   written only for activities and for nodes that are data elements (`has_data_element`:
   display nodes except options, notes and calculates).
2. An option code is the option name. A select whose options are all yes / no names
   (`true/yes/1/y`, `false/no/0/n`, built-in or written out) is a `BOOLEAN` data element without
   option set; a comparison or `selected()` between it and an option becomes `== true` /
   `== false`. Any other option-set data element has `optionSetValue: true` and a rule variable
   with `useCodeForOptionSet: true`; `selected()` on a select_one is `#{x} == 'code'`. Options
   carry `optionSet` and `sortOrder`.
3. A note is never a data element. Relevance true or absent: its text is appended to the current
   section `description`. Otherwise: a `DISPLAYTEXT` action (`location: feedback`, `content` =
   the note text) on a rule whose condition is the relevance.
4. Data element `description` = `hint` and `help`, joined by " — " (the Capture tooltip
   collapses line breaks).
5. `tricc.yaml` `parameters.dhis2_org_units` (a UID or a list) → `program.organisationUnits`.
   Without it the build logs a warning: assign the program by hand after the import. The
   parameters reach the strategy through `TriccIntervention.parameters`, set by
   `BaseInputStrategy.new_project`.
6. `compulsory` = `required` is a static true (`1`, `yes`, `true`) **and** the node has no
   relevance. A `SETMANDATORYFIELD` rule requires the field when it has a relevance and a static
   true `required` (condition: the relevance), or a conditional `required` (condition: the
   relevance `&&` the required condition).
7. Program-owned UIDs = `generate_id("<program uid>:<name>")` (`program_id`): stage, sections,
   stage data elements, rules, rule variables. Data elements, option sets and options stay keyed
   by name and are shared between programs.

Display choices (#117 appendix, recommendation accepted): help / hint in the data element
description, conditional notes as `DISPLAYTEXT`, static notes in the section description, no
custom form. Org units: a project setting, since `tricc.yaml` `parameters` is the place for
per-output settings (`languages`, `image_max_*`).

### 3. Code checklist

- [x] `generate_relevance`: single negation; skip nodes without a data element (`has_data_element`).
- [x] `get_option_value` without the concept map; options out of `concept_map`; option `code` =
      name; `is_boolean_select`, `boolean_literal`, `boolean_answer_operands`;
      `tricc_operation_selected` / `_equal` / `_not_equal`; `useCodeForOptionSet`;
      `optionSetValue` with `optionSet`.
- [x] `generate_note` (`DISPLAYTEXT` / section description); `note` no longer mapped to
      `LONG_TEXT`; `clean_section` keeps and merges section descriptions.
- [x] `display_text`, `get_description` → data element `description`.
- [x] `TriccIntervention.parameters`, `new_project`; `org_units` → `organisationUnits` or warning.
- [x] `is_compulsory`, `show_condition`, `generate_required_rule` (`SETMANDATORYFIELD`).
- [x] `program_id` for program-owned UIDs.
- [x] Options: `optionSet`, `sortOrder`.
- [x] An unresolved `TriccReference` (a name) serializes as `#{name}` (a `required` condition
      is not reference-resolved).
- [x] Docs: `docs/cli-and-inputs.md` (DHIS2 output), `docs/tricc.yaml.template`, CHANGELOG.

### 4. Tests

`tests/test_strategies/test_dhis2_export.py` on the fixture project
`tests/data/projects/dhis2_export/` (static note, help / hint, `required: false`, select_one,
built-in and written-out yes / no, rhombus with two notes, three conditional questions, a
conditional `required`, a calculate, `parameters.dhis2_org_units`). Each group was seen failing
before its commit:

| Defect | Tests |
| ------ | ----- |
| (a) (c) | `test_hidefield_condition_is_the_negated_relevance`, `test_no_hidefield_on_a_calculate` |
| (b) | `test_option_codes_are_the_option_names`, `test_option_set_variable_reads_the_code`, `test_select_one_condition_compares_the_code`, `test_yes_no_with_written_options_is_boolean`, `test_select_with_option_set_has_option_set_value` |
| (d) | `test_notes_are_not_data_elements`, `test_conditional_note_is_a_displaytext_rule`, `test_static_note_is_the_section_description` |
| (e) | `test_help_and_hint_are_the_data_element_description` |
| (f) | `test_program_org_units_from_tricc_yaml`, `test_program_without_org_units_warns`, `test_required_false_is_not_compulsory`, `test_conditional_required_is_a_setmandatoryfield_rule` |
| (g) | `test_two_programs_with_the_same_questions_share_no_program_uid`, `test_program_uids_are_unique` |
| (h) | `test_required_field_with_a_relevance_is_not_compulsory` |
| (i) | `test_options_reference_their_option_set` |

### 5. Acceptance criteria

- The fixture's metadata imports into DHIS2 2.42.7 with no error and nothing ignored
  (`importMode=VALIDATE` and commit; re-import updates all 49 objects).
- In the web Capture app (checked headless with Playwright, 2026-12-03): the empty form shows the
  static note under the section title and the "Negative" note in Feedback; weight 35 shows
  "Weight checked twice", weight 12 hides it; "Productive" shows "Days with a productive cough";
  "Has symptom? Yes / No" switches the Feedback note; "Fever? Yes" shows "Days with fever" and
  "Temperature" (required, weight > 30); the (i) icon of the weight shows hint and help;
  completing the event with the shown required fields empty is blocked; filled, the event is
  stored with every value (`cough_kind` = `wet`, booleans `true` / `false`).
- Full suite and `flake8` on the touched lines green.

---

## Open questions

None.

## Decisions

- 2026-12-03: approved in conversation (@delcroip), to be fixed in PR #133.
- 2026-12-03: display — help / hint in the data element description, conditional notes as
  `DISPLAYTEXT` rules, static notes in the section description, no custom form
  (recommendation of the #117 appendix accepted).
- 2026-12-03: org units — `tricc.yaml` `parameters.dhis2_org_units`; without it, a build warning
  and the manual assignment.
- 2026-12-03: (g), (h), (i) found while verifying in the test bed and fixed in the same PR, as
  they block the import or the conditional display that (a)–(f) fix.
