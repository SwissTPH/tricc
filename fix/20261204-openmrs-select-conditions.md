# Bug: OpenMRS: conditions on a select compare option names, but the stored value is the concept UUID

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Issue**         | #143 |
| **Branch target** | `fix/143-146-openmrs-bundle` → `develop` |
| **Scope**         | `OpenMRSStrategy` (`tricc_oo/strategies/output/openmrs_form.py`) |
| **Related**       | #129 (PR #140, end-to-end check in O3 3.8.0, spec `fix/20261203-openmrs-undefined-constants.md` §6); same bundle: `fix/20261204-openmrs-version-function.md` (#145), `fix/20261204-openmrs-dropdown-freeze.md` (#144), `fix/20261204-openmrs-metadata.md` (#146) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

A condition on a `select_one` / `select_multiple` answer is written as `cough.includes('no')`, using the option name. In the O3 form engine the field's value is the answer concept UUID, so the condition never matches:

- After "Cough = No", Weight and every field after it stay hidden.
- While the select is still empty the expression throws, and the dependent fields are shown.
- Calculated fields such as `rash` / `pain` (`signs.includes('rash')`) are never true. The engine also warns that the field id `'rash'` is quoted as a string.

### Who is affected

Every OpenMRS form with a condition or a calculation on a select answer.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Conditions compare with the answer's concept UUID (or the engine's value for that option). | They compare with the option name and never match. |

### How to reproduce

1. Build a project with a select and a question shown on one of its options with `-O OpenMRSStrategy` (`tests/data/yaml/edge_labels.yaml`).
2. Load the form in O3 (skill `tricc-openmrs-form` in `workplace_openmrs`), answer the select: the dependent question stays hidden.

### Out of scope

- Yes/no questions: they were already compared with CIEL 1065 / 1066 (`_boolean`).
- Number comparisons on an empty field (`weight <= 10` is true in JavaScript while `weight` is null): a separate question about empty values, not about selects.

---

## Part II — Fix approach

### 1. Root cause

`Answer("no")` edges and `selected(...)` reach the strategy as `TriccOperation(selected, [<select node>, TriccStatic('no')])`. `get_tricc_operation_operand` writes a string `TriccStatic` as `'no'`, the option **name**; the concept map (`concept_map`, filled in `generate_base`) is only used for `TriccNodeSelectOption` operands and in `generate_question`'s answer list. `tricc_operation_selected` then writes `field.includes(value)` for both kinds of select:

- `select_one`: the engine value is a string (the answer UUID), so `includes` is a substring test on the wrong literal; with no answer the value is `undefined` and `.includes` throws (`evaluateExpression` catches it, returns null, and a null `hideWhenExpression` shows the field).
- `select_multiple`: the value is a list of answer UUIDs; `'rash'` is never in it. Because a calculated field is also called `rash`, the engine's dependency tracking sees the quoted field id and warns.

`tricc_operation_count` has the same empty-field problem (`signs.length`). The `(x ?? [])` wrapper in `get_tricc_operation_operand` for `TriccNodeSelect` is never reached, because `TriccNodeSelect` is a `TriccNodeInputModel` and that branch comes first.

### 2. Fix

Rule: when an expression compares a select with an option, the literal is the answer concept the form lists for that option (`answer_concept(option.name)`: CIEL 1065 / 1066 for `true` / `false`, the uuid5 concept otherwise), and the expression does not throw on an empty field.

- `answer_concept(name)`: one function for the `answers` list of a question and for the conditions, so both always agree. The UUIDs do not change.
- `select_answer_literal(select, value, value_expr)`: maps an option name (`TriccStatic` string or `TriccNodeSelectOption`) to the quoted answer concept, looked up among the select's options (warning if it is not one of them).
- `selected`: `select_one` → `(cough === '<uuid>')`; `select_multiple` (and anything that is not a known select) → `((signs ?? []).includes('<uuid>'))`. The `??` operator is supported by `@openmrs/esm-expression-evaluator`.
- `equal` / `not_equal` with a select on the left: the same literal mapping.
- `count`: `(x ?? []).length`.

### 3. Code checklist

- [x] `answer_concept()`, used by `generate_question` and the conditions.
- [x] `select_answer_literal()` and `_select_of()`.
- [x] `tricc_operation_selected`: `===` for select_one, `(x ?? []).includes(...)` for select_multiple.
- [x] `tricc_operation_equal` / `not_equal` on a select; `tricc_operation_count` with `?? []`.
- [x] Regression tests.

### 4. Tests

In `tests/test_strategies/test_openmrs_form_output.py` (fixture `edge_labels.yaml`), all failing before the change:

- `test_select_one_condition_uses_the_answer_concept`: Weight's `hideWhenExpression` holds `cough === '<uuid of No>'`.
- `test_select_multiple_condition_uses_the_answer_concept`: Rash size holds `(signs ?? []).includes('<uuid of Rash>')`; the `rash` / `pain` calculations are `((signs ?? []).includes('<uuid>'))`.
- `test_every_quoted_select_value_is_a_concept`: every literal after `includes(` or `=== ` is a concept UUID (or the version).

### 5. Acceptance criteria

- In O3, after "Cough = No" Weight is shown; with Cough empty or "Yes" it is hidden; ticking "Rash" shows Rash size.
- No expression error in the console while the selects are empty, and no "quoted field id" warning.

---

## Open questions

None.

## Decisions

- 2026-12-04: approved in conversation (@delcroip).
- 2026-12-04: `===` for select_one instead of `includes` (recommendation accepted): exact match, and no exception on an empty field.
