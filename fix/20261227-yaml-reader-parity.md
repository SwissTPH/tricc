# YamlStrategy stalls on projects that DrawioStrategy builds: save targets, option labels, expanded gotos

| Field             | Value                                                                                              |
| ----------------- | -------------------------------------------------------------------------------------------------- |
| **Status**        | Implemented                                                                                        |
| **Approval**      | Approved (2026-11-23, in conversation)                                                             |
| **Issue**         | #<n> (draft PR #204)                                                                               |
| **Branch target** | `fix/<n>-yaml-reader-parity` → `develop`                                                           |
| **Scope**         | `YamlStrategy` (`_register_save_concepts`), `visitors/tricc` (`replace_node`, option labels in `process_operation_reference`) |
| **Related**       | Global ALMANACH native project (`global-almanach` branch `feature/tricc-project`, `global.tricc/`); `fix/20261203-yaml-flow-node-types.md`, `fix/20261203-yaml-called-activity-not-main.md`, `fix/20261204-not-available-single-option.md`, `fix/20261202-simplify-operations.md`, `fix/20261012-yaml-edge-labels.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

Revised 2026-12-27: the spec was written on 2026-11-23 (`fix/20261123-yaml-reader-parity.md`,
draft PR #204) with ten points. Seven were fixed on `develop` in the meantime; they are listed
under "Already fixed on develop" and only their regression tests are kept.

---

## Part I — Issue analysis

### Symptoms

The Global ALMANACH child algorithm builds from its draw.io files. The same algorithm, saved
as a native TRICC project (`tricc.yaml` + activity YAML), stops in the after-test form with
"Reference not found in codesystems", and logs a CRITICAL "has no options" error for a
decision that reads an option of a prefilled question.

### Who is affected

Native (DrawTRICC) projects with a CodeSystem where a calculation reads a `save` target before
the question that saves it is asked, or where a decision reads an option label of a question
that was prefilled earlier in the form.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| A calculation reading a saved value waits for the question that saves it | The build stops: "Reference not found in codesystems" |
| An option label is read from the question | "node Populate|... has no options" (CRITICAL) in the log |
| An expanded goto leaves its page | The goto stays in the page next to the activity that replaced it |

### How to reproduce

`tests/data/projects/yaml_parity_save/` (save target) and
`tests/data/yaml/yaml_parity_option_label_prefilled.yaml` (option label), built with
`tests/build.py -I YamlStrategy`; `yaml_parity_goto_then_end.yaml` for the goto.

### Out of scope

- `DrugDosage` with a `null` argument: `DrugDosage` now reads a decision table (RFC #85).
- Content issues of the Global project.

### Already fixed on develop

| Point (2026-11-23) | Fixed by |
| ------------------ | -------- |
| 1. `link_in` / `link_out` skipped | 79841af (#152, `fix/20261203-yaml-flow-node-types.md`) |
| 2. goto expansion linked the caller's next node into the callee | 17a1066 (#151, `replace_node` links in the page) |
| 3. any page became a start page | 17a1066 (#151, `fix/20261203-yaml-called-activity-not-main.md`) |
| 4. only `TriccNodeCalculate` collected as dangling | 17a1066 (#151) |
| 5. `wait` and `bridge` skipped | 79841af (#152) |
| 6. a CQL `null` argument crashed the export | af7a368 (#131, `TriccNull`, `fix/20261202-simplify-operations.md`) |
| 7. end versions joined across pages | 0fbe486 (#157, version inheritance at export) and 17a1066 (`set_prev_next_node` passes its activity on) |
| 8. a not-available node got no parent | 99d2af3 (#156, `assign_not_available_parent`) |

---

## Part II — Fix approach

### 1. Root cause

1. **`replace_node` tests `old in page.nodes`** (`visitors/tricc.py`) on a dict keyed by id; a
   node never equals a string, so the expanded goto stayed in the page.
2. **A `save` target read before its question fails.** `process_reference` waits on a name not
   processed yet only when a project CodeSystem lists it, and exits otherwise. Draw.io adds
   every `save` target to the code systems (`get_activity_details`); a native project's
   terminology lists node names, not the generated `save` targets.
3. **An option label is looked up on a version without options.** `"q"[label]` is translated
   on the last processed version of `q`; in an after-test form that is the hand-off populate
   node, which has no options.

### 2. Fix

1. `replace_node` removes the expanded node by id (`old.id in page.nodes`).
2. `YamlStrategy._register_save_concepts`: a `save` target that no project CodeSystem holds is
   added to the calculate dictionary (`calculate_code_system_key`, as
   `register_param_concepts`), with the question's data and concept type. Only when the
   project has CodeSystems: without any, an unknown name already waits.
3. `process_operation_reference` translates an option label on the last processed version that
   can translate it (`_last_version_with_options`: `options`, or the `option_codes` of an
   encounter read of a required select, `feature/20261204-requires-derived-calculates.md`);
   with none yet it waits, without a log.

### 3. Code checklist

- [x] `strategies/input/yaml.py`: `_register_save_concepts`
- [x] `visitors/tricc.py`: `replace_node`, `_has_option_codes`, `_last_version_with_options`
- [x] fixtures and `tests/test_yaml_reader_parity.py`
- [x] docs: `docs/cli-and-inputs.md` (YAML input), `docs/testing/transformation-test-coverage.md`

### 4. Tests

`tests/test_yaml_reader_parity.py`, one fixture per point of the 2026-11-23 spec. On `develop`
(5f211fd) 21 of 25 pass (regression coverage for the points above); these fail without the fix:

| Test | Fixture |
| ---- | ------- |
| `test_expanded_goto_leaves_the_page` | `yaml_parity_goto_then_end.yaml` |
| `test_save_target_is_a_known_concept`, `test_calculate_reading_a_later_save_target_builds` | `projects/yaml_parity_save/` |
| `test_option_label_is_read_from_the_question_not_the_prefilled_value` | `yaml_parity_option_label_prefilled.yaml` |

`yaml_parity_null_operand.yaml` no longer holds the `DrugDosage` node (it needs a decision
table now); its tests check `TriccNull` with develop's renderings (DHIS2 `false`).

### 5. Acceptance criteria

- The fixtures build; `pytest tests/` green; no new flake8 finding.

---

## Open questions

None.

## Decisions

- 2026-11-23: approved in conversation.
- 2026-12-27: rebased on `develop`; points 1-8 dropped as already fixed (table above), points
  9, 10 and the `replace_node` key test kept.
