<!-- fix: slug=fhir-is-true-on-number -->

# FHIR: `is true` / `is false` on a number never matches (skin questions hidden)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `FHIRStrategy` (CQL and FHIRPath `istrue` / `isnottrue` / `isfalse` / `isnotfalse`) |
| **Related**       | XLSForm `tricc_operation_istrue` / `isfalse` (booleans as 1 / 0: `>= 1`, `= 0`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH History and Physical on the openSRP app: in Skin, the rash question and the list
of skin problems never show. They follow a rhombus `"CHE.B14S2.DE09" is false` on "No skin
problem", a calculate `if not("CHE.B14S1.DE02" is true) then 1 else 0` (an integer item).
FHIRPath writes `.where($this = false)`, never true for an integer. CHT writes
`${CHE_B14S2_DE09}=0`.

### Who is affected

FHIR and OpenSRP relevances and calculates testing a number with `is [not] true / false`.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `is false` on 0 holds (as in XLSForm / CHT). | Never holds in FHIRPath; CQL `Integer is false` does not translate. |

### How to reproduce

`tests/data/projects/truth_on_number`: a 1 / 0 calculate, a question shown when it `is false`.

### Out of scope

- Authoring the calculate as a boolean (content).

---

## Part II — Technical specification

### Root cause

The FHIRPath writers compare the operand with the boolean literal; the CQL writers use
`is true` / `is false`, a Boolean test. XLSForm reads booleans as 1 / 0 and writes `>= 1` / `= 0`.

### Fix approach

Rule: when the operand of `is [not] true / false` is an integer or decimal item, `true` means
`>= 1` and `false` means `= 0`, as in XLSForm: FHIRPath `.where($this >= 1).exists()` (`empty()`
for `not`), CQL `((x >= 1) is true)` (`is not true` for `not`). Other operands are unchanged.

### Code checklist

- [x] `tricc_oo/strategies/output/fhir_form.py`: `_is_number_operand`, `_cql_truth`,
      `_fhirpath_truth`; the eight writers use them.

### Tests

- [x] `tests/test_fhir_truth_on_number.py` on `tests/data/projects/truth_on_number`: the
      calculate is an integer item, `is false` is `$this = 0`, `is true` is `$this >= 1`. Fails
      before the fix.

### Acceptance criteria

- Global ALMANACH: the rash question and the skin problem list show when the child has a skin
  problem; the CQL libraries translate.

---

## Open questions

None.

## Decisions

- 2026-12-09: the XLSForm meaning (`>= 1`, `= 0`), so every output reads the same content alike.
