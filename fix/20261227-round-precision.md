<!-- fix: slug=round-precision -->

# Round(x, precision) loses its precision in every output

| Field             | Value                                                                                   |
| ----------------- | --------------------------------------------------------------------------------------- |
| **Status**        | Approved (2026-12-27, in conversation)                                                  |
| **Issue**         | —                                                                                       |
| **Branch target** | `fix/round-precision` → `develop` (stacked on #213)                                     |
| **Scope**         | `XLSFormStrategy` (and its CDSS / CHT / CHT-HF subclasses), `OpenMRSStrategy`, `DHIS2Strategy`, `FHIRStrategy` → `OpenSRPStrategy` (CQL and FHIRPath) |
| **Related**       | `tricc_oo/visitors/constant_eval.py` (build-time folding, RFC #86); review of #211 (finding 7) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

An author writes `Round(weight / height, 1)` to show a value with one decimal. The form rounds it
to a whole number instead: every output drops the second argument.

### Who is affected

Every output that declares `Round`: XLSForm, CDSS, CHT and CHT-HF forms, OpenMRS, DHIS2, FHIR and
OpenSRP. The HTML preview does not declare `Round` and is not affected.

### Expected vs actual

| Expression          | Expected | Actual (form at runtime)                  | Folded at build time |
| ------------------- | -------- | ----------------------------------------- | -------------------- |
| `Round(2.345, 1)`   | 2.3      | 2 (`round(2.345)`, `Round(2.345)`, …)      | 2.3                  |
| `Round(w, 2)`       | w to 2 decimals | w to a whole number                 | (not constant)       |

The same expression gives one value when TRICC folds it at build time and another when the form
computes it.

### How to reproduce

1. A calculate `Round(${w}, 1)`; build with `XLSFormStrategy`: the calculation reads `round(${w})`.

### Out of scope

- Binary floating-point drift at exact decimal halves: ODK, Enketo, CHT, OpenMRS and DHIS2 compute in
  binary doubles, so `Round(2.345, 2)` may give 2.34 at runtime (2.345 × 100 is 234.4999…) while
  the decimal folding gives 2.35. No XPath or JavaScript form fixes this without a decimal type.
- Halves of negative numbers in DHIS2 (`d2:round` rounds them away from zero, CQL toward +∞).
- HTML preview and CHT `context.expression`: they declare no `Round`.

---

## Part II — Fix approach

### 1. Root cause

Each writer's `tricc_operation_round` uses `ref_expressions[0]` only:
`xls_form.py` (`round(x)`), `openmrs_form.py` (`round(x)`), `dhis2_form.py` (`d2:round(x)`),
`fhir_form.py` (`Round(x)` in CQL, `x.select($this.round())` in FHIRPath). The registry declares
`Round(value, precision?)` and `constant_eval._round` honours the precision.

### 2. Fix

Rule: `Round(x, p)` computes, in each output, `x` rounded to `p` decimals, halves toward +∞ where
the runtime allows it (CQL semantics, as the folding does). No precision, or a literal 0, keeps
the current `round(x)` form.

- Languages with a precision argument use it: CQL `Round(x, p)`, FHIRPath `x.round(p)`.
- Languages whose round gives a whole number scale: `round(x * 10^p) / 10^p`.
  - XPath (ODK, Enketo, CHT): `round(x * 100) div 100`; a non-literal `p` writes `pow(10, p)`.
  - OpenMRS (JavaScript): `Math.round(x * 100) / 100`, `Math.pow(10, p)`. The writer used `round(x)`,
    which is not a JavaScript function; its siblings already write `Math.floor` and `Math.pow`.
  - DHIS2: `d2:round(x * 100) / 100`; a non-literal `p` writes `(10 ^ p)` (the DHIS2 expression
    grammar's power operator).
- A literal precision is written as an integer (CQL and FHIRPath require Integer) and folded to
  its factor (`10`, `100`, `0.1`) in the scaled forms. An arithmetic `x` is bracketed.

Shared helpers in `base_output_strategy.py`: `round_precision(original_references)` (the literal
precision, or `None`) and `scaled_round(...)` (the scaled form for a given language).

### 3. Code checklist

- [x] `base_output_strategy.round_precision`, `scaled_round`
- [x] `XLSFormStrategy.tricc_operation_round`
- [x] `OpenMRSStrategy.tricc_operation_round`
- [x] `DHIS2Strategy.tricc_operation_round`
- [x] `FHIRStrategy.tricc_operation_round` (CQL) and `tricc_operation_fhirpath_round`

### 4. Tests

`tests/test_round_precision.py`:

- for each output, the text written for `Round(x)`, `Round(x, 0)`, `Round(x, 1)`, `Round(x, -1)`,
  `Round(a + b, 2)` and a non-literal precision;
- the capability statements stay unchanged (`test_output_capabilities`);
- folded vs runtime: the XPath is evaluated with lxml and the OpenMRS JavaScript with Node (when
  installed) for values whose decimal halves are exact in binary, and must equal
  `evaluate_constant` of the same expression.

### 5. Acceptance criteria

- No output drops the precision of `Round`.
- The folded value and the runtime value agree on the test values.
- `Round(x)` keeps its current text in XLSForm, DHIS2 and FHIR.

---

## Open questions

None.

## Decisions

- 2026-12-27: XPath scales with `round()` rather than ODK's two-argument `round(x, p)`, which
  Enketo and older CHT do not all support and which rounds halves away from zero.
- 2026-12-27: OpenMRS writes `Math.round`, as its other math writers do.
