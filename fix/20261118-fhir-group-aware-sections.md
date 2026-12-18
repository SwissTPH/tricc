# FHIR output: sections are not in the CHT order

| Field | Value |
|-------|-------|
| **Status** | Implemented |
| **Approval** | Approved (2026-11-18, in conversation: "please make fhir group aware (important to have coherent rendering at export)") |
| **Branch target** | `develop` |
| **Scope** | `FHIRStrategy` → `OpenSRPStrategy` |
| **Related** | `fix/20261118-fhir-end-node-process-skip.md`, `fix/20260823-questionnaire-item-order.md` (superseded sort) |
| **Origin** | Global Almanach: Vitamin A / deworming is asked before the clinical questions in FHIR, after them in CHT; the convulsion treatment text sits after the next question. |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The same drawing gives sections in another order in FHIR than in CHT, some sections nested
in others (weight inside "Additional clinical questions"), and texts away from the question
they follow. Logic that depends on "what came before" (end boxes) cannot match CHT.

### Who is affected

Every FHIR / OpenSRP export.

### Expected vs actual

| | Expected (as CHT) | Actual |
|---|---|---|
| Section order | the XLSForm walk order | sorted by distance in the graph |
| Nesting | one flat group per run of an activity | groups nested by call stack |
| Activity left and resumed | a second group for the rest | items moved into the first group |
| Hidden calculates | after the sections | inside groups (lost when the group is hidden) |

### How to reproduce

`tests/data/yaml/end_gate_sections.yaml`: the fever module was nested in the registration
group, the prevention module not.

### Out of scope

Drawn sub-groups (`TriccGroup`) inside an activity are not separate FHIR groups.

---

## Part II — Fix

### Root cause

`FHIRStrategy.generate_base` placed items with a push/pop stack and `process_base` sorted
them by `(path_len, sequence)`. XLSForm writes in `activity_export`: its callback defers a
node of another group than `cur_group`, each stashed node is walked with its own group, a
wait is deferred until the pages it waits for are done (`process_reference`), and the walk
runs after earlier walks have set every `path_len`.

### Fix approach

* `FHIRStrategy._walk_group_aware`: the `activity_export` stash loop with `cur_group`;
  `generate_base` and the dry `_settle_walk` (three passes, to set `path_len`) defer a node
  of another group and a wait whose awaited nodes are not processed (unless the walk is
  stuck, `warn`).
* `_place_item`: a run of nodes of one group is one top-level group (the activity start is
  the header, placed with the first item); a later run opens `<linkId>_<n>`
  (`_open_section`), which gets the header's enableWhen once complete
  (`_sync_section_continuations`). Hidden items are top-level and moved after the sections
  (`_move_hidden_items_last`). The `path_len` sort is removed.

### Tests

* `tests/test_strategies/test_fhir_end_gate_sections.py` (flat, flow order, continuation).
* Global: registration sections in the CHT order; UAT checks and Playwright scenarios pass;
  convulsion treatment text right after the convulsion question.

### Acceptance criteria

* FHIR top-level groups are in the XLSForm section order, with no nested activity groups.
