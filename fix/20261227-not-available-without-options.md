# A "cannot be measured" box: its "[title]" is lost, and "is true" on it never holds in FHIR

| Field | Value |
|-------|-------|
| **Status** | Implemented (2026-12-27, PR #206 rebased; approved 2026-11-18, in conversation: "for now keep same approach as select simple with support of the cht display features") |
| **Branch target** | `rebase/206` → `develop` |
| **Scope** | `visitors/tricc` (`split_not_available_label`, `get_select_not_available_options`), so draw.io and `YamlStrategy`; `FHIRStrategy` → `OpenSRPStrategy` (`_fhirpath_truth`, `_fhirpath_choice_presence`) |
| **Related** | `fix/20261204-not-available-single-option.md` (the one option, on `develop`), `feature/20260902-not-available-title-options.md`, `docs/nodes/not_available.md` |
| **Origin** | UAT export checks on the global Almanach child package: `code-vs-boolean` (3 expressions compare the box's code with `true`). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

Revised 2026-12-27: the first version (2026-11-18, never merged) also restored the one option of
a box without rows; `develop` has had it since `fix/20261204-not-available-single-option.md`
(PR #156). This version keeps the two parts still missing.

---

## Part I — Issue analysis

### Symptoms

- A box written `[Weight] cannot be measured` shows the whole text as its one choice and no
  question title; the author meant "Weight" as the title and "cannot be measured" as the choice.
- In FHIR, the logic that reads such a box (`"weight_na" is true`) compares the chosen code with
  `true`, which never holds: the questions it shows stay hidden.

### Who is affected

Every project that draws `not_available` as a single box (global Almanach and older content);
the FHIR part, every FHIR / OpenSRP package that tests a coded question with `is true` /
`is false`.

### Expected vs actual

| | Expected | Actual |
|---|---|---|
| `[Weight] cannot be measured`, no rows | question "Weight", option "cannot be measured" | no question text, option "[Weight] cannot be measured" |
| FHIR `"box" is true` | an option is chosen: `…answer.exists()` | `…value.code.where($this = true).exists()`: always false |

### How to reproduce

`tests/data/yaml/not_available_tick_box.yaml`, built with `XLSFormCHTStrategy` and `FHIRStrategy`.

### Out of scope

- A box with option rows: unchanged.
- FHIR does not make the box required while the measurement is empty (CHT does).

---

## Part II — Fix

### Root cause

- `get_select_not_available_options` labels the option with the whole box text and clears the
  question label.
- `FHIRStrategy._fhirpath_truth` writes `where($this = true)` whatever the operand type; on a
  `choice` item the operand is the code.

### Fix approach

- `split_not_available_label(label)`: `[Title] text` → (`Title`, `text`); otherwise (`None`, whole
  text). `get_select_not_available_options` uses it, so draw.io and YAML both follow it.
- `FHIRStrategy._fhirpath_choice_presence`: on a choice (not a yes/no boolean item), `is true` /
  `is not false` is `(…answer).exists()`, `is false` / `is not true` is `(…answer).empty()`, as
  XLSForm's "any option selected".

### Tests

- `tests/test_not_available_options.py`: `[…]` split, draw.io box with a bracketed lead.
- `tests/test_strategies/test_not_available_export.py`: CHT label and choices, FHIR item and
  `is true` (the bracketed label and `is true` fail on `develop` @ 5f211fd).

### Acceptance criteria

- No coded answer is compared with a Boolean in FHIR output (UAT check `code-vs-boolean`).
- A bracketed lead is the question label in every strategy.

## Open questions

None.

## Decisions

- 2026-11-18: a box without rows is one tick box, `[…]` lead as title; `is true` means an
  option is chosen (in conversation).
- 2026-12-27: rescoped to the title and FHIR `is true`; the one option is on `develop`.
