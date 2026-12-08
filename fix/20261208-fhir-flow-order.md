# Bug: FHIR questions out of flow order (called activity after the next segment, processes reversed)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-08; reported by the user comparing og and oo on Global ALMANACH) |
| **Branch target** | `fix/fhir-flow-order` → `develop` |
| **Scope**         | `FHIRStrategy` (`generate_base` nesting: `_parent_group_item`, `_activity_items`; `process_base`: `_sort_questionnaires`), `OpenSRPStrategy.process_chain` |
| **Related** | `feature/20261120-questionnaire-pages.md` (sections), `feature/tricc-segment.md`, tricc_og `og-order` (the same order in og) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH `child`, OpenSRP:

- The PlanDefinition runs the processes backwards: Record And Report first, Registration last.
- The registration Questionnaire opens with the danger signs and the follow-up questions; the
  registration questions (disclaimer, age, sex) come after them.

The XLSForm of the same project is in flow order.

### Cause

- **Nesting by walk order.** An item went in the group on top of a walk-time stack, popped at
  any `end` / `activity_end`. The segments of a process are parallel branches of the main flow;
  the walk stashes an activity called through a goto (`seg_registration_child` → `registration`)
  and goes on with the next segment. The next segments nested in the open registration segment
  and were emitted first; the called activity came after them, at the top level.
- **Questionnaire order.** The Questionnaires (and the PlanDefinition actions,
  `process_chain`) came in the order the walk reached them.

## Part II — Fix

- An item nests in the group of its activity instance; the group of an activity (its start) in
  the group of its caller (`_activity_items`, keyed by activity, `_parent_group_item`). No stack.
- `_sort_questionnaires`: the Questionnaires in care process order (`main`, then `PROCESSES`),
  so the PlanDefinition actions follow it.
- The segments of one process keep their order (the `activity` list of the intervention).

## Tests

`tests/test_fhir_flow_order.py` on `tests/data/projects/flow_order` (two segments of one
process, the first calling an activity through a goto; a later process listed first): the called
activity's questions before the next segment's, the PlanDefinition in care order. Both fail on
develop. Global ALMANACH `child`: the PlanDefinition runs Registration … Record And Report, the
registration opens with disclaimer, age, sex; the question order against the XLSForm goes from
0.30 to 0.52 (difflib ratio; the rest: the XLSForm puts the re-asked values first and the danger
signs before the follow-up).
