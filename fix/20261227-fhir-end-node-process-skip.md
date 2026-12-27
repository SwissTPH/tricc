# FHIR output: an "end" box does not skip the activities called after it in the same segment

| Field | Value |
|-------|-------|
| **Status** | Implemented (2026-12-27, PR #206 rebased; approved 2026-11-18, in conversation: "go ahead with the end node fix") |
| **Branch target** | `rebase/206` → `develop` |
| **Scope** | `FHIRStrategy` → `OpenSRPStrategy` (`_compose_activity_group_relevance`, `_earlier_section_end_gate`) |
| **Related** | `feature/20261209-fhir-session-values.md` and `feature/20261210-fhir-session-cql-and-intervention-skip.md` (End item, segment and process skip), `fix/20261214-segment-end-gating.md` (segments in order), `fix/20261208-fhir-flow-order.md`, `feature/20261120-questionnaire-pages.md` (sections) |
| **Origin** | Global Almanach in the OpenSRP web app: after a convulsion with fever, Vitamin A / deworming is still asked; CHT stops and goes to the tests. |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

Revised 2026-12-27: the first version (2026-11-18, never merged) also exported the End item and
the segment skip; `develop` has had both since the FHIR session-values work (PR #184, #186). This
version keeps only what is still missing.

---

## Part I — Issue analysis

### Symptoms

A path that ends on an "end" box inside an activity ("Jump to test" after a severe
classification) does not stop the FHIR form: the activities called after it in the same part of
the form (Vitamin A / deworming, HIV prevention) are still asked. CHT skips them.

### Who is affected

Every FHIR / OpenSRP package whose drawing ends paths early with `end` boxes inside called
activities.

### Expected vs actual

| | Expected (as CHT) | Actual |
|---|---|---|
| End box reached in an activity | the activities called after it are skipped | they are still shown |
| Activity that leads to the end box | still shown | shown |

### How to reproduce

`tests/data/yaml/end_gate_sections.yaml`: registration calls a fever module, then a prevention
module; a fever reaches an end box sending to `diagnostic-testing`. The CHT form gates the
prevention group on `${end_fever_Vv_1}<1`; the FHIR prevention section has no gate.

### Out of scope

The End item itself, the gate of later segments and processes, and the PlanDefinition skip:
already on `develop`.

---

## Part II — Fix

### Root cause

`FHIRStrategy._end_skip_expression` (through `_segment_end_gate`) gates a segment on the Ends of
earlier segments and processes. An End in the **same** segment is skipped
(`end_position >= position`), so an activity group called after it in that segment is never
gated. XLSForm gates every group after it (`get_process_skip_expression`).

### Fix approach

`_compose_activity_group_relevance` also ANDs `_earlier_section_end_gate(node, processed_nodes)`
into the relevance of a called activity (not the segment itself):

- every End in `processed_nodes` of the same segment (`_segment_activity`), not inside the
  activity (`_in_activity`), whose item is before the activity's item in the same Questionnaire
  (`_group_position`);
- that can skip this process (`_end_value(end) > process rank`);
- term: `(End > rank) is not true`, the same as the segment gate.

The activity-done record and the sections read the activity's relevance, so they get the gate.

### Tests

`tests/test_strategies/test_fhir_end_gate_sections.py`: the prevention activity's relevance reads
the End item, the fever activity's does not (the first fails on `develop` @ 5f211fd).

### Acceptance criteria

- An activity called after an End in the same segment carries the End gate; the activity that
  reaches the End does not.

## Open questions

None.

## Decisions

- 2026-11-18: FHIR skips the groups after an End as XLSForm does (in conversation).
- 2026-12-27: rescoped to the same-segment case; the rest is on `develop`.
