# `end`: the path stops here

Closes a path: "End of ALMANACH", or "Jump to test" when a classification sends the child
to the tests (an end of a later process).

## Authoring

| Field | Meaning |
|---|---|
| `name` | flag name (several boxes may share it: they are versions of one flag) |
| `process` | empty: the form ends; `pause`; or a later process (`diagnostic-testing`, …): jump to it |

```yaml
- id: end_fever
  type: end
  name: end_fever
  label: "Jump to tests"
  process: diagnostic-testing
```

## Meaning

* The flag is true once the path reaches the box (any version of it).
* Every section **after** it is skipped: an end with no process, `pause`, or a later
  process than the section's. A section that leads to the end is not skipped.

## Export contract

| Strategy | Flag | Sections after it | Status |
|---|---|---|---|
| `XLSFormStrategy`, `XLSFormCHTStrategy` | `calculate` row | group `relevance` `and ${end}<1` (`get_process_skip_expression`) | Supported |
| `FHIRStrategy` / `OpenSRPStrategy` | hidden calculated `boolean` item | group `enableWhenExpression` `and (<end>…= true).empty()` (`_add_end_gates`) | Partial: same Questionnaire only |
| `DHIS2Strategy`, `OpenMRSStrategy` | — | — | Not checked against this contract |

"After" is the XLSForm walk order; FHIR uses the same group-aware walk
(`fix/20261118-fhir-group-aware-sections.md`).

## Tests

* `tests/test_strategies/test_fhir_end_gate_sections.py`.
* Global UAT scenario "vitamin A / deworming is skipped after convulsion with fever".

## History

* `fix/20261118-fhir-end-node-process-skip.md`: FHIR exports the flag and the gate.
