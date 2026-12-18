# FHIR output: an "end" box does not stop the form

| Field | Value |
|-------|-------|
| **Status** | Implemented |
| **Approval** | Approved (2026-11-18, in conversation: "go ahead with the end node fix") |
| **Branch target** | `develop` |
| **Scope** | `FHIRStrategy` → `OpenSRPStrategy`, `converters/fhir/questionnaire_item_mapper` |
| **Related** | `fix/20261118-fhir-group-aware-sections.md` (needed for the XLSForm order), `docs/nodes/end.md`, `feature/20261117-activity-procedure-dedup.md` |
| **Origin** | Global Almanach in the OpenSRP web app: after a convulsion with fever, Vitamin A / deworming is still asked; CHT stops and goes to the tests. |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

A path that ends on an "end" box ("End of ALMANACH", "Jump to test" after a severe
classification) does not stop the FHIR form: the sections after it are still asked
(Vitamin A / deworming, HIV prevention, vaccination after a very severe febrile disease).

### Who is affected

Every FHIR / OpenSRP package whose drawing ends paths early with `end` boxes.

### Expected vs actual

| | Expected (as CHT) | Actual |
|---|---|---|
| End box reached | the sections after it are skipped | nothing: the end box is not exported |
| Section that leads to the end box | still shown | shown |

### How to reproduce

`tests/data/yaml/end_gate_sections.yaml`: a fever ends the path (end box of the
`diagnostic-testing` process); the prevention section after it stays enabled.
Global: scenario "vitamin A / deworming is skipped after convulsion with fever".

### Out of scope

An end box in one Questionnaire cannot skip sections of another one (the end flag is not
recorded); the next Questionnaire is chosen by the PlanDefinition.

---

## Part II — Fix

### Root cause

`questionnaire_item_mapper.NODE_TYPE_TO_FHIR` mapped `end` to no item, and the FHIR group
relevance never applied the XLSForm rule `get_process_skip_expression`
(`serializers/xls_form.start_group`): skip a group once an end node with no process,
`pause` or a later process was reached.

### Fix approach

* `end` is a hidden calculated boolean (`CALCULATE_NODE_TYPES`); its value is the path
  that reaches it, merged over its versions as in XLSForm.
* `FHIRStrategy._add_end_gates` (after the calculates, before pruning): each activity group
  gets `(<end>.answer…where($this = true).empty())` for the last version of each end
  reference the walk met before the group (`_ends_before`, recorded in the group-aware
  base walk), same Questionnaire only, never an end that reads the group's own answers.
* The activity-done record (`_activity_shown_fhirpath`) includes the gate, so a skipped
  group is not recorded as done.

### Tests

* `tests/test_strategies/test_fhir_end_gate_sections.py` (fails before).
* Global UAT scenarios: convulsion + fever hides Vitamin A (`end_fever_Vv_3` true), fever
  without danger sign keeps it.

### Acceptance criteria

* An activity group after an end box carries the end gate; the group that sets it does not.
