# Bug: OpenMRS: the form freezes when a hidden calculation reads a dropdown or multi-select

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Issue**         | #144 |
| **Branch target** | `fix/143-146-openmrs-bundle` → `develop` |
| **Scope**         | `OpenMRSStrategy` (`tricc_oo/strategies/output/openmrs_form.py`, `map_tricc_type_to_rendering`) |
| **Related**       | #129 (PR #140, end-to-end check in O3 3.8.0, spec `fix/20261203-openmrs-undefined-constants.md` §6); same bundle: `fix/20261204-openmrs-version-function.md` (#145), `fix/20261204-openmrs-select-conditions.md` (#143), `fix/20261204-openmrs-metadata.md` (#146) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The O3 form engine loops forever when a hidden calculated field reads a field rendered as `select` (dropdown) or `multiCheckbox` (searchable multi-select). The unmodified `edge_labels` test form freezes on the first answer. The same form works when those fields are rendered as `radio` / `checkbox`.

### Who is affected

Every OpenMRS form with a calculation that reads a select.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The form stays usable after answering. | The page freezes on the first answer. |

### How to reproduce

1. Build `edge_labels` with `-O OpenMRSStrategy` and load it in O3 3.8.0.
2. Answer the first select: the page hangs.

### Out of scope

- Fixing the form engine itself (see §6: an upstream report is worth making).

---

## Part II — Fix approach

### 1. Root cause

`OpenMRSStrategy.map_tricc_type_to_rendering` maps `select_one` → `select` (Carbon `Dropdown`) and `select_multiple` → `multiCheckbox`, which the engine's schema transformer turns into `checkbox` + `isCheckboxSearchable` (Carbon `FilterableMultiSelect`). TRICC writes a hidden calculated field for most select answers (an `Answer(...)` edge or `selected(...)` becomes a calculate, e.g. `rash`, `pain`, the `end_*` flags). In O3 3.8.0 (form engine app 13.0.1) the page stops responding as soon as such a select changes. The loop is in the form engine, not in the TRICC expressions: the same expressions work with `radio` / `checkbox`.

### 2. Fix

Rule: the OpenMRS output renders `select_one` (including yes/no) as `radio` and `select_multiple` as `checkbox` (plain checkbox group). These hold the same values (answer concept UUID, list of UUIDs), so conditions and saved obs are unchanged. For long option lists a dropdown would be nicer; it can come back once the engine is fixed.

### 3. Code checklist

- [x] `map_tricc_type_to_rendering`: `select_one` / `select_yesno` → `radio`, `select_multiple` → `checkbox`, with a docstring pointing here.
- [x] Regression test.

### 4. Tests

`tests/test_strategies/test_openmrs_form_output.py::test_selects_render_as_radio_and_checkbox` (`edge_labels.yaml`): `fever` and `cough` are `radio`, `signs` is `checkbox`, no `select` / `multiCheckbox` in the form. It failed before the change.

### 5. Acceptance criteria

- `edge_labels` built with `-O OpenMRSStrategy` can be filled and saved in O3 3.8.0 without freezing.

### 6. Form-engine bug (upstream)

Yes, this looks like an engine bug worth reporting to `openmrs-esm-form-engine-lib` (not reported by this fix). Minimal repro in O3 3.8.0 (form engine app 13.0.1), patient chart → Clinical forms, form with an encounter type and these three questions (concepts `…a1` Coded with answers CIEL 1065 / 1066, `…a2` Numeric):

```json
[
  {"id": "q", "type": "obs", "label": "Fever?", "questionOptions": {"rendering": "select",
    "concept": "0f0f0f0f-0000-4000-8000-0000000000a1",
    "answers": [{"label": "Yes", "concept": "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
                {"label": "No", "concept": "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}]}},
  {"id": "t", "type": "obs", "label": "Temperature", "questionOptions": {"rendering": "number",
    "concept": "0f0f0f0f-0000-4000-8000-0000000000a2"}},
  {"id": "c", "type": "control", "label": "", "hide": {"hideWhenExpression": "true"},
   "questionOptions": {"calculate": {"calculateExpression": "q === '1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'"}}}
]
```

Choose "Yes" in the dropdown: the tab stops responding (Playwright times out on the next screenshot). Checked on 2026-12-04 with the `tricc-openmrs-form` skill:

| Variant | Result |
| ------- | ------ |
| as above (`select` + calculation reading `q`) | freezes |
| `multiCheckbox` + `(q ?? []).includes('1065…')` | freezes |
| `radio` + same calculation | works, saves 2 obs |
| `select`, calculation removed | works |
| `select`, calculation `t > 37` (does not read `q`) | works |

So the trigger is a calculated field that **depends on** a dropdown or searchable multi-select. A likely lead, not verified: `Dropdown` mutates `field.questionOptions.answers` in a `useMemo` (`options.unshift(NullSelectOption)`), and Carbon's `Dropdown` / `FilterableMultiSelect` re-fire `onChange` when their items or selection prop change, which re-runs the dependent calculation.

---

## Open questions

None.

## Decisions

- 2026-12-04: approved in conversation (@delcroip).
- 2026-12-04: radio / checkbox for every select, no option-count threshold for a dropdown (recommendation accepted): any select can feed a calculation.
- 2026-12-04: the upstream report is left to the maintainers, with the repro in §6.
