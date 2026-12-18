# A "cannot be measured" box drawn without reasons cannot be ticked

| Field | Value |
|-------|-------|
| **Status** | Implemented |
| **Approval** | Approved (2026-11-18, in conversation: "for now keep same approach as select simple with support of the cht display features") |
| **Branch target** | `develop` |
| **Scope** | `converters/xml_to_tricc`, `YamlStrategy`, `XLSFormStrategy` → `XLSFormCHTStrategy`, `FHIRStrategy` → `OpenSRPStrategy` |
| **Related** | `feature/20260902-not-available-title-options.md` (rule replaced for boxes without rows), `docs/nodes/not_available.md`, `fix/20261118-fhir-cross-questionnaire-reference.md` |
| **Origin** | UAT export checks on the global Almanach child package: four visible `choice` items with no option (weight, MUAC, respiratory rate, SpO2 "cannot be measured"). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

"Weight cannot be measured", "MUAC can not be measured", "Unable to perform respiratory rate"
and "Oxygen saturation: cannot be measured" show no option to tick, in CHT (an empty
`select_one` list) and in FHIR (a `choice` with no `answerOption`). The clinician cannot record
that a measurement was impossible; where the box is required, the form cannot be finished.
In FHIR, the logic that reads these boxes (`… is true`) compared the chosen code with `true`,
which is never true.

### Who is affected

Every project that draws `not_available` as a single box, the way it was drawn before
2026-09-02 (global Almanach and older content).

### Expected vs actual

| | Expected | Actual (since 2026-09-02) |
|---|---|---|
| Box without option rows | one option to tick, labelled with the box text | no option |
| Question label | hidden in CHT, or the `[…]` lead | the box text, or `__NO_LABEL__` in builds before 2026-09-02 |
| FHIR `"box" is true` | an option is chosen | `…value.code.where($this = true)`: always false |

### How to reproduce

`tests/data/yaml/not_available_tick_box.yaml`, built with `XLSFormCHTStrategy` and `FHIRStrategy`.

### Out of scope

* A not_available box with a shared choice list of reasons (in design).
* FHIR does not make the box required while the measurement is empty (CHT does): recorded as
  *Partial* in `docs/nodes/not_available.md`.

---

## Part II — Fix

### Root cause

`feature/20260902-not-available-title-options.md` kept only authored `select_option` rows
("do not invent a synthetic option"), so a box without rows got `options = {}` in
`xml_to_tricc.add_tricc_base_node` and in `YamlStrategy`. Before that change the legacy option
existed but its question label was the internal marker `__NO_LABEL__`, written as is.

### Fix approach

* `visitors/tricc.split_not_available_label`: `[Title] text` → (`Title`, `text`); otherwise
  (`NO_LABEL`, whole text).
* A box without rows gets the legacy option back (`get_select_not_available_options`, value
  `1`) labelled with the text; the node label is the title or `NO_LABEL`. Same in draw.io and
  YAML. Boxes with rows are unchanged.
* `serializers/xls_form.get_xfrom_trad`: a `NO_LABEL` label is written as
  `strategy.get_empty_label()` (CHT `NO_LABEL`, hidden by CHT).
* FHIR: a `NO_LABEL` item has empty `text`; `is true` / `is not false` on a coded (non yes/no)
  question is `…answer.exists()`, `is false` / `is not true` is `…answer.empty()`
  (`_fhirpath_choice_presence`), like XLSForm's "any option selected".

### Tests

* `tests/test_not_available_options.py`: one-box parse, `[…]` split, YAML without options.
* `tests/test_strategies/test_not_available_export.py`: CHT label / choices, FHIR item and `is true`.
* UAT export checks on global: `choice-options` 4 → 0, `code-vs-boolean` 3 → 0; CQL libraries
  translate on HAPI 8.12.

### Acceptance criteria

* Every not_available box has at least one answerable option in every strategy.
* No coded answer is compared with a Boolean in FHIR output.
* The per-strategy contract is in `docs/nodes/not_available.md`.
