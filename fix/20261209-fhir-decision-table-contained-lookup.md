<!-- fix: slug=fhir-decision-table-contained-lookup -->

# FHIR: a large decision table written inline blocks the form (WHO growth charts)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `FHIRStrategy` (`decision_table_calls`, `fhirpath_table_call`, `_attach_decision_table_resources`, CQL `DMN_CALL`), `serializers/dmn_instance` (FHIRPath dialect, `contained_parameters`), `capabilities/fhir` |
| **Related**       | `feature/20261123-dmn-instance-lookup.md` (the ODK instance; its implementation notes name this FHIR analogue as not done), `feature/20261123-decision-tables.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH on the openSRP app: History and Physical opens on a blank screen and the app
stays at 100 % CPU. Its zscores (`WFL`, `WFH`, `WFA`) are written as one nested `iif` per row of
the WHO chart and per l / m / s lookup: `WFL` is 2 MB of FHIRPath (5 208 `iif`), the form 4.3 MB.
The SDK runs a regex over every `calculatedExpression` (`detectExpressionCyclicDependency`) and
evaluates them before it shows anything.

### Who is affected

FHIR and OpenSRP exports calling a decision table larger than the inline threshold, in practice
every zscore (`wfa`, `wfh`, `wfl`, … built in).

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| A few kB per zscore; the form opens. | 0.3–2 MB per zscore; the form never renders. |

### How to reproduce

`tests/data/projects/zscore_lookup`: `Zscore('wfh', "sex", "height", "weight")`, FHIR export:
the `calculatedExpression` is 1.9 MB.

### Out of scope

- `rule_order` (list) results: still inline (no large list table in use).
- The CQL side (computed once at `$populate`): still the inline expansion.

---

## Part II — Technical specification

### Root cause

`FHIRStrategy` did not keep table calls (`decision_table_calls` false), so the expansion
(`IFS` over every row) reached the FHIRPath writer. The ODK export reads a large table from a
secondary instance (`serializers/dmn_instance`); the dmn-instance spec left the FHIR analogue, a
resource contained in the Questionnaire, for later.

### Fix approach

Rules:

1. `FHIRStrategy.decision_table_calls = True`: calls arrive as `DMN_CALL` (inline expansion,
   table, policy, output, arguments). CQL writes the inline expansion.
2. FHIRPath: a table with more rows than `decision_table_max_inline_rows` (tricc.yaml, default
   10, as ODK), policy `first` / `unique`, is read from the Questionnaire's contained
   `Parameters` `dmn-<table>`:
   `%questionnaire.contained.where(id='dmn-<table>').parameter.where(<pred>).first().part.where(name='o<j>').value`.
   Smaller tables and `rule_order` stay inline.
3. The rows are the ODK instance items (`instance_items`): one `parameter` per item, one `part`
   per set column (bounds as decimals, outputs with their type). The predicate is the ODK one
   (`input_predicate`) with a FHIRPath dialect: a column is `part.where(name='<c>').value`, an
   empty argument `(<arg>).empty()`.
4. Each Questionnaire whose items read a table contains it once
   (`_attach_decision_table_resources`).
5. `capabilities/fhir`: feature `decision_table_calls` (no `W_OUTPUT_LIMIT` for large tables).
6. FHIRPath `power`: `iif((base).empty() or (exponent).empty(), {}, (base).power(exponent))`.
   HAPI's `power()` throws on an empty operand; once the form rendered (rule 2), a zscore
   evaluated before the weight and height are entered crashed the app.

### Code checklist

- [x] `tricc_oo/serializers/dmn_instance.py`: `Dialect` / `FhirPathDialect`, `contained_parameters`,
      `fhirpath_lookup_expression`; the XPath output is unchanged.
- [x] `tricc_oo/strategies/output/fhir_form.py`: `decision_table_calls`, `fhirpath_table_call`,
      CQL `DMN_CALL`, `_attach_decision_table_resources`.
- [x] `capabilities/fhir/statement.json`: `features: ["decision_table_calls"]`.

### Tests

- [x] `tests/test_fhir_decision_table_lookup.py` on `tests/data/projects/zscore_lookup`: the zscore
      reads the contained table (no `iif`, < 10 kB, four lookups), the table is contained once with
      every item, a row holds the WHO l / m / s, `power()` is guarded. Fails before the change
      (inline expression).
- [x] `tests/test_dmn_instance.py` (ODK) unchanged and passing.
- Checked with HAPI's FHIRPath engine (`org.hl7.fhir.r4` 6.0.22), girl 87.3 cm: median weight
  z = 0 and 10 kg z = −2.0987123 with both the lookup and the inline expansion (1.9 MB); the
  lookup evaluates in about half the time. With the height or every answer missing, the
  guarded zscore is empty (it threw before).

### Acceptance criteria

- Global ALMANACH: no `calculatedExpression` of History and Physical above a few kB; the form
  opens on the app.

---

## Open questions

None.

## Decisions

- 2026-12-09: the contained-resource lookup (option 1) rather than CQL (not live while the weight
  is typed) or SDC variables (the rows stay) (user).
