<!-- fix: slug=fhir-required-expression-value -->

# FHIR: an item with a conditional `required` crashes the openSRP form

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `FHIRStrategy._apply_item_required` |
| **Related**       | `fix/20261209-fhir-decision-table-contained-lookup.md` (found once History and Physical rendered) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH History and Physical on the openSRP app crashes as it draws its first page:
`NullPointerException ... Boolean.booleanValue()` in `Questionnaire$QuestionnaireItemComponent.getRequired`
(`HeaderView.bind`, `appendAsteriskToQuestionText`). Four choice items (`CHE_B6_DE08`,
`CHE_B6_DE20`, `CHE_B24_G_DE02`, `CHE_B10S2_DE09`) have a conditional `required`.

### Who is affected

FHIR and OpenSRP exports with an input whose `required` is an expression.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The form renders; the item is optional where the expression is not evaluated. | The app crashes on the item. |

### How to reproduce

An integer with `required: age > 1`: the item has `_required` (`cqf-expression`) and no
`required`; HAPI parses a `BooleanType` with an extension and a null value.

### Out of scope

- Evaluating the conditional `required` on the app: android-fhir reads `cqf-expression` only on
  text elements.

---

## Part II — Technical specification

### Root cause

`_apply_item_required` writes only `_required` for an expression. HAPI's `getRequired()` unboxes
the primitive's value, which is null.

### Fix approach

Rule: an item with a `required` expression also has `"required": false`. A renderer that
evaluates the expression replaces the value; android-fhir, which does not, sees the item optional
(as before) and no longer crashes.

### Code checklist

- [x] `tricc_oo/strategies/output/fhir_form.py`: `_apply_item_required` sets `required: false`
      next to `_required`.

### Tests

- [x] `tests/test_strategies/test_fhir_required_items.py`: the three expression cases expect
      `required` false next to `_required` (they asserted no `required`, the crashing shape).

### Acceptance criteria

- Global ALMANACH History and Physical renders on the app.

---

## Open questions

None.

## Decisions

- 2026-12-09: `false` rather than `true` as the static value: with the expression not evaluated
  by android-fhir, `true` would make the item always required.
