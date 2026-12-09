<!-- fix: slug=fhir-and-or-brackets -->

# FHIR: an `or` inside an `and` loses its brackets (questions shown to the wrong children)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `FHIRStrategy` (`tricc_operation_and`, `tricc_operation_fhirpath_and`), `base_output_strategy.bracket_or_operands` |
| **Related**       | `feature/20261123-dmn-instance-lookup.md` (same bracketing rule for arithmetic, `bracket_arithmetic`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH registration on the openSRP app: "Continue to assess the sick child" and "Oral
fluid test results" are shown to every child of 12 months or more. The question follows
"Obstructed or absent breathing = yes" and a rhombus `age_in_months < 12` whose two branches
both lead to it. The FHIRPath `enableWhenExpression` reads
`DE01 = true and age < 12 or age >= 12 or DE02 = true`. CHT writes
`(DE01 = 1 and (age < 12 or age >= 12)) or DE02 = 1`.

### Who is affected

FHIR and OpenSRP relevances and calculates where an `or` (often an inlined relevance) is an
operand of an `and`.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `a and (b or c)` | `a and b or c`, read `(a and b) or c` |

### How to reproduce

`FHIRStrategy.tricc_operation_fhirpath_and(["a = true", "b < 12 or b >= 12"])` returns
`a = true and b < 12 or b >= 12`.

### Out of scope

- XLSForm / CHT (already bracketed).

---

## Part II — Technical specification

### Root cause

The FHIRPath and CQL `and` writers join the operand texts with `" and "`. An operand that is an
`or` (an inlined relevance arrives as text) is not bracketed, and both languages bind `and`
tighter than `or`.

### Fix approach

Rule: an operand of `and` with an `or` / `xor` / `implies` outside brackets and quotes is
bracketed (`bracket_or_operands`, text based so inlined relevances are covered).

### Code checklist

- [x] `tricc_oo/strategies/output/base_output_strategy.py`: `bracket_or_operands`.
- [x] `tricc_oo/strategies/output/fhir_form.py`: both `and` writers use it.

### Tests

- [x] `tests/test_and_or_brackets.py`: the helper (bracketed, already bracketed, quoted, inside a
      call), both writers, the CQL of an `and` over an `or`. The writer test fails before the fix.

### Acceptance criteria

- Global ALMANACH registration: "Continue to assess" and "Oral fluid test results" are shown only
  on their branches.

---

## Open questions

None.

## Decisions

- 2026-12-09: text-based detection, as relevances are inlined as text before the `and` joins them.
