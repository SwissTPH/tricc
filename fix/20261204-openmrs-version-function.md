# Bug: OpenMRS: `version()` is not a form-engine function

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Issue**         | #145 |
| **Branch target** | `fix/143-146-openmrs-bundle` → `develop` |
| **Scope**         | `OpenMRSStrategy` (`tricc_oo/strategies/output/openmrs_form.py`) |
| **Related**       | #129 (PR #140, end-to-end check in O3 3.8.0, spec `fix/20261203-openmrs-undefined-constants.md` §6); same bundle: `fix/20261204-openmrs-select-conditions.md` (#143), `fix/20261204-openmrs-dropdown-freeze.md` (#144), `fix/20261204-openmrs-metadata.md` (#146) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The generated `version` calculated field uses `version()`, which the O3 form engine does not know. It logs an error and the field's value is null.

### Who is affected

Every OpenMRS form built by TRICC.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The form version is stored (e.g. written as a literal at build time). | The field is null and an error is logged. |

### How to reproduce

Build any project with `-O OpenMRSStrategy`, open the form in O3 and look at the console.

### Out of scope

- Saving the version with each encounter as an obs: the field is hidden, and the O3 form engine does not submit hidden fields. The encounter points to the form, whose record carries the version.

---

## Part II — Fix approach

### 1. Root cause

`OpenMRSStrategy.inject_version()` (called from `__init__`) adds a hidden calculated field with `calculateExpression: "version()"`. The O3 form engine evaluates expressions with `@openmrs/esm-expression-evaluator` (jsep) against the field values and the `CommonExpressionHelpers`; there is no `version` helper, so the call fails (`console.error` in `evaluateExpression`) and the value stays null. The build version is computed in `execute()` (`%Y%m%d%H%M`, the same as XLSForm) but never reaches the form: `form_data["version"]` is the constant `"1.0"`.

### 2. Fix

Rule: the OpenMRS form carries the build version as data, never as a runtime call.

- `inject_version(version)` is called from `execute()` with the build version. It sets `form_data["version"]` to it (stored on the OpenMRS form record, as XLSForm writes it in `settings`) and writes the hidden `version` field with the string literal `'<version>'` as its `calculateExpression`.
- The field is still first among the calculated fields.

### 3. Code checklist

- [x] `inject_version(version)`: literal `calculateExpression`, `form_data["version"]` set.
- [x] Called from `execute()` instead of `__init__`.
- [x] Regression test.

### 4. Tests

`tests/test_strategies/test_openmrs_form_output.py::test_version_is_a_build_time_literal` builds `edge_labels.yaml`: no `version()` anywhere, the `version` field's expression is `'<12 digits>'`, and `form["version"]` is the same value. It failed before the change (`version()` in the form).

### 5. Acceptance criteria

- No `version()` in any OpenMRS output.
- In O3, the `version` field evaluates without a console error, and the form record shows the build version.

---

## Open questions

None.

## Decisions

- 2026-12-04: approved in conversation (@delcroip).
- 2026-12-04: the form-level `version` becomes the build version instead of `"1.0"` (recommendation accepted): one value for the form record and the hidden field.
