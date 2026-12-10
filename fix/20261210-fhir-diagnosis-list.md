<!-- fix: slug=fhir-diagnosis-list -->

# FHIR: DiagnosisList returned its first operand (Treatment crashed)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `feature/fhir-session-values` → `develop` |
| **Scope**         | `FHIRStrategy` (FHIRPath dispatcher, `diagnosis_list` writers, contained `Parameters`) |
| **Related**       | `fix/20261209-fhir-decision-table-contained-lookup.md` (the same contained-table pattern) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH on the openSRP app: the Treatment form (dispense-medications) crashed with or
without a diagnosis: "Unable to convert a QuestionnaireResponseItemAnswerComponent to a
Reference". `fup_diag` = `DiagnosisList("final.CHE.B23.DE31", …)` was exported as
`%resource.item.where(linkId='…DE31').answer`.

### Who is affected

FHIR / OpenSRP forms with `DiagnosisList`, and any operator without a FHIRPath writer.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The labels of the diagnoses that hold, joined (XLSForm: `concat(if(dx = 1, 'Label,', ''), …)`) | FHIRPath and CQL: the first operand, as is |

### How to reproduce

`tests/data/projects/diagnosis_list`: two diagnoses with CodeSystem labels, `DiagnosisList` in the
same form (FHIRPath) and in a later form (CQL).

### Out of scope

- A ValueSet of the diagnoses read by CQL (`ExpandValueSet`), to share the labels and their
  translations with CQL: to check on the app's terminology provider first.

---

## Part II — Technical specification

### Root cause

`FHIRStrategy.tricc_operation_diagnosis_list` returned `ref_expressions[0]`. FHIRPath has no writer
of its own, and the FHIRPath dispatcher fell back to the CQL writers for any operator without one
(`add_or`, `diagnosis_list`, `native`, `parenthesis`): a CQL text in a FHIRPath expression.

### Fix approach

- **Capability**: the FHIRPath dispatcher writes only operators with a FHIRPath writer; any other
  raises `NotImplementedError`, so a calculate falls back to CQL and a relevance gets no
  `enableWhenExpression`, never a CQL text. `add_or` and `parenthesis` get FHIRPath writers (same
  text); `native` (passed through as written) has none.
- **FHIRPath**: a `Parameters` `diagnosis-labels` contained in the Questionnaire, one parameter per
  diagnosis (`name` = code, part `display` = the CodeSystem display, else the code), like the
  decision tables:
  `%questionnaire.contained.where(id='diagnosis-labels').parameter.where(name in (iif(<dx1 true>,
  'c1', {}) | …)).part.where(name='display').value.join(', ')`. Table order is the order of first use.
- **CQL**: `Combine(List<String>{ if <dx1 true> then 'Label 1' else null, … }, ', ')`.

### Code checklist

- [x] `tricc_oo/strategies/output/fhir_form.py`: dispatcher without CQL fallback;
      `tricc_operation_fhirpath_add_or` / `_parenthesis`; `tricc_operation_diagnosis_list`,
      `tricc_operation_fhirpath_diagnosis_list`, `_diagnosis_labels`,
      `_attach_diagnosis_label_resources`.

### Tests

- [x] `tests/test_fhir_diagnosis_list.py`: the contained table and the FHIRPath; the CQL `Combine`;
      no bare `.answer`; an operator without FHIRPath writer raises.
- [x] The FHIRPath evaluated with HAPI (`org.hl7.fhir.r4` 6.0.22): both diagnoses `Pneumonia,
      Malaria`, one `Pneumonia` / `Malaria`, none `''`.

### Acceptance criteria

- Global ALMANACH: no `calculatedExpression` ends with `.answer`; Treatment opens.

---

## Open questions

None.

## Decisions

- 2026-12-10: a contained table (as the zscore lookup) rather than the labels inlined in each
  expression; a ValueSet for CQL is a follow-up (user).
