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

* The flag is set once the path reaches the box (any version of it).
* Everything **after** it, up to the process it sends to, is skipped: the later activities of
  its segment, the later segments of its process, and the processes before the target. An end
  with no process or `pause` skips the rest of the intervention. The activity that leads to the
  end is not skipped.

## Export contract

| Strategy | Flag | What is skipped | Status |
|---|---|---|---|
| `XLSFormStrategy`, `XLSFormCHTStrategy` | `calculate` row | group `relevance` `and ${end}<1` (`get_process_skip_expression`) | Supported |
| `FHIRStrategy` / `OpenSRPStrategy` | hidden `integer` item: the order of the target process when reached (no process / `pause`: 1000) | activity `(End > <process order>) is not true`: later segments and processes (`_segment_end_gate`, earlier forms read from `%session`), later activities of the same segment (`_earlier_section_end_gate`); the PlanDefinition skips later processes (`MaxEnd()`) | Supported |
| `DHIS2Strategy`, `OpenMRSStrategy` | — | — | Not checked against this contract |

Segments of one process run in the intervention's order (`fix/20261214-segment-end-gating.md`).

## Tests

* `tests/test_segment_end_gating.py`, `tests/test_fhir_session_values.py`.
* `tests/test_strategies/test_fhir_end_gate_sections.py`: same-segment activities in FHIR.
* Global UAT scenario "vitamin A / deworming is skipped after convulsion with fever".

## History

* `feature/20261209-fhir-session-values.md`, `feature/20261210-fhir-session-cql-and-intervention-skip.md`:
  FHIR End item, segment and process skip, PlanDefinition skip.
* `fix/20261214-segment-end-gating.md`: segments in order, an end stops the later ones.
* `fix/20261227-fhir-end-node-process-skip.md`: FHIR skips the activities after an end in the
  same segment.
