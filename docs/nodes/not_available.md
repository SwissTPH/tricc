# `not_available`: "cannot be measured"

The opt-out next to a measurement (weight, MUAC, respiratory rate, SpO2): instead of a value,
the clinician ticks that it could not be measured, or picks why.

## Authoring

Two ways to draw it; both are a single-choice question.

| Drawing | Question label | Options |
|---|---|---|
| One box, no `select_option` rows | The leading `[…]` of the box text, if any; otherwise none | **One** option: value `1`, label = the box text (without the `[…]` lead) |
| Stacked box (like `select_one`) with `select_option` rows | The header text | Each row (`name` = stored value, label = row text) |

```text
"Weight cannot be measured"        → no question label, option "Weight cannot be measured"
"[Weight] cannot be measured"      → question "Weight", option "cannot be measured"
```

YAML: `type: not_available`. Without `options` it is the one-box form (same `[…]` rule);
with `options` each one is a reason.

```yaml
- id: weight_na
  type: not_available
  name: weight_na
  label: "[Weight] cannot be measured"
```

The box opts out of the question its incoming arrow comes from.

## Meaning

* **Shown only while the measurement is empty.** A value entered above hides it.
* **Measure or tick.** While the measurement is empty, ticking is required.
* **`"weight_na" is true`** means *an option is chosen* (any reason), not "the code equals
  `true`". `is false` / `is not true` mean *no option is chosen*.
* Outgoing edges attach to every option, so any reason continues the path.

## Export contract

| Strategy | Question | Options | Shown / required | `is true` | Status |
|---|---|---|---|---|---|
| `XLSFormStrategy` (ODK) | `select_one list_<name>`; no title → the strategy's empty label | `choices` rows, one-box form: value `1` | `relevance` and `required`: measurement empty | any option selected | Supported |
| `XLSFormCHTStrategy` | as ODK; no title → `NO_LABEL` (CHT hides it) | as ODK | as ODK, plus `constraint` | as ODK | Supported |
| `FHIRStrategy` / `OpenSRPStrategy` | `choice` item; no title → empty `text` | `answerOption`, one-box form: code `1`, `display` = box text | `enableWhenExpression`: measurement `.answer.empty()` | `…answer.exists()` (`_fhirpath_choice_presence`) | Partial: **not required** when the measurement is empty |
| `DHIS2Strategy`, `OpenMRSStrategy` | mapped to `BOOLEAN` / `checkbox` | — | — | — | Not checked against this contract |

A new strategy must at least: give the one-box form exactly one answerable option, read
`is true` as "an option is chosen", and hide the box once the measurement has a value.

## Tests

* `tests/test_not_available_options.py`: parsing (draw.io and YAML), `[…]` split.
* `tests/test_strategies/test_not_available_export.py`: CHT labels and choices, FHIR item,
  options and `is true` (fixture `tests/data/yaml/not_available_tick_box.yaml`).
* UAT export checks (`tests/uat`): `choice-options` (a visible choice with no option),
  `code-vs-boolean` (a coded answer compared with `true`).

## History

* `feature/20260902-not-available-title-options.md`: header title and several reasons.
* `fix/20261204-not-available-single-option.md`: a box without rows is one tick box again
  (the 2026-09-02 change had left it with no option at all); the box opts out of the question
  its arrow comes from (YAML too).
* `fix/20261227-not-available-without-options.md`: `[…]` title; FHIR `is true`.
