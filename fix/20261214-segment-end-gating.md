# Bug: Segments of one process ignore each other's order and end: danger signs asked after the visit has ended

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-14; approved 2026-12-14, in conversation) |
| **Branch target** | `fix/187-segment-end-gating` → `develop` |
| **Scope**         | base input (`BaseInputStrategy.execute_linked_process`), every output strategy through the main flow |
| **Issue**         | #187 |
| **Related**       | `fix/20261208-fhir-flow-order.md` (the same walk behaviour, FHIR item nesting), `feature/tricc-segment.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

In Global ALMANACH, the child intervention has three segments in the Registration process, listed in this order:
1. registration, which ends the visit for an infant under 2 months;
2. follow-up, which ends the visit after the follow-up questions;
3. danger signs.

In the CHT form:
- The first danger-sign question came before registration and was always shown.
- The other danger-sign questions came before the follow-up and did not stop on a follow-up visit.

The cdss-test-harness danger-signs suite passed 28/42, against 42/42 for the release form.

### Who is affected

Every output of a project where several segments share a process and a segment calls an activity through a `goto`, or reaches an `end` after one. Global ALMANACH `child` and `yi` are both affected.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The segments of a process come in the intervention's `activity` order. | They come in walk order. A called activity comes after the next segments. |
| An `end` reached in a segment stops every later segment. | An `end` gated only the nodes the walk processed after it. |
| A segment before the `end` is not gated by it. | The registration could depend on the follow-up's `end`. |

### How to reproduce

Build `tests/data/projects/segment_end_gating` (from the issue) with `XLSFormStrategy`.

### Out of scope

- The FHIR item nesting, already fixed in `fix/20261208-fhir-flow-order.md`.
- Global ALMANACH content.

---

## Part II — Fix approach

### 1. Root cause

`BaseInputStrategy.execute_linked_process` builds the main flow:
- Processes are chained in care order (`PROCESSES`) with a `TriccNodeWait`, which waits for every segment of the previous process.
- All segments of one process are linked to the same bridge or wait, so they are parallel branches.

The walk processes parallel branches in any order. It stashes an activity called through a `goto` and goes on with the next branch, so a later segment can be processed before an earlier segment's called activity and its `end`.

`get_process_skip_expression` gates a node only with the `end` nodes already in `processed_nodes`. An `end` processed after a later segment's nodes therefore does not gate them, and it can gate an earlier segment walked after it.

### 2. Fix

Rule: the segments form a chain. The processes go in care order, and the segments of a process in the order they were loaded, which is the intervention's `activity` list (or the page order of a draw.io file). Each segment starts from a `TriccNodeWait` on the segment before it; the first starts from the main start.

The walk therefore reaches a segment only after the previous segment's nodes, including its called activities and `end` nodes, are processed. The existing end gating then applies to every later segment and never to an earlier one. No change is needed in the gating code.

### 3. Code checklist

- [x] `execute_linked_process`: one wait per segment on the previous segment, instead of one wait per process on all the previous process's segments.
- [x] `docs/tricc-elements.md`: segment order and the reach of an `end`.

### 4. Tests

`tests/test_segment_end_gating.py` on `tests/data/projects/segment_end_gating`: three segments of `registration`, the first two calling an activity through a `goto`. It checks that:
- the questions come in the segments' order;
- the danger-sign questions are gated by both ends;
- the follow-up is gated by the registration's end;
- the registration is not gated by any end.

All three tests fail on `develop` @ c30b788.

### 5. Acceptance criteria

- The regression tests pass, and so does the full suite (no new failures against `develop`).
- Global ALMANACH `child`, CHT: the danger signs come after the follow-up and are gated by `end_reg` and `end_follow_up_child`. The cdss-test-harness danger-signs suite improves on 28/42 and no other suite regresses.

---

### 6. Results (2026-12-14)

- **Full test suite:** 2564 passed, against 2561 on `develop` plus the 3 new tests. No failures.
- **Global ALMANACH `child`, CHT:**
  - Order: registration, then follow-up, then danger signs. The danger-signs group is gated on `end_follow_up_child`, whose calculation carries `end_reg`.
  - cdss-test-harness suites: danger-signs 28 → 39/42, diarrhoea 33 → 41/42. The other four suites have the same failures as before.
  - The three danger-signs failures left are not caused by this fix:
    - the young-infant exclusion is no longer in the child form's source;
    - the sex question is now read from the contact summary;
    - a known source defect (DS-DE04).

## Open questions

None.

## Decisions

- 2026-12-14: segments of one process run in sequence, in the intervention's order (in conversation).
