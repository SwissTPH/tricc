# Bug: FHIR expressions read items of another process's Questionnaire on `%resource`

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-08; reported by tricc-ab from the BKM app on Global ALMANACH, fixed through populate as the user asked) |
| **Branch target** | `fix/fhir-cross-questionnaire-reads` → `develop` |
| **Scope**         | `FHIRStrategy` (`_fhirpath_node_answer`, `_encounter_carry_item`, `generate_export`), `structuremap.build_extraction_rule` (`carried`), Helper `GetEncounterObservationCodings` |
| **Related** | `fix/20260820-opensrp-inherited-value.md` (out-of-process versions), `feature/20260929-cql-populate-wiring.md` (populate reads, §6 §8), `fix/20261207-cql-typed-populate-reads.md`, `fix/20261208-fhir-flow-order.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH `child` on the BKM app: History And Physical opens blank. Its section gates are
hidden booleans whose `calculatedExpression` reads Registration items, e.g. `Temperature
Measurement`:

```
(%resource.item.where(linkId='n82f9376c331e9c70_Ss_1').item.where(linkId='CHE_B7_B8_B9_DE01')
  .answer.where($this.value.code = 'CHE.B7.B8.B9.DE03').exists()).not()
```

`CHE_B7_B8_B9_DE01` is in the Registration Questionnaire. 678 of the 1939 FHIRPath expressions
of the export name a `linkId` that is not in their own Questionnaire (child determine-diagnosis
57/57, history-and-physical 61/190, dispense-medications 199/374; yi history-and-physical
70/125, …). Registration reads only itself and works.

### Cause

`%resource` is the QuestionnaireResponse being filled. A node reference became the item's path
looked up in *any* Questionnaire (`_item_path_for_link_id` falls back to every bucket), so a
value answered in an earlier process was read where it can never be. A calculate fell back to CQL
only when none of its references was in the form; a relevance (`enableWhenExpression`, the hidden
activity gates) is FHIRPath only and never fell back.

The value is in the encounter: the earlier form's extraction recorded it as an Observation (or
Condition) on the current Encounter, which the app passes to every form of the session
(`encounterid`).

## Part II — Fix

- **Carry item.** A node referenced from a Questionnaire that does not hold its item gets, once
  per Questionnaire, a hidden item `enc_<linkId>` of the source item's type (`repeats` kept, no
  `answerOption`: `initial` next to it breaks the form). Its CQL `initialExpression` reads the
  value from the encounter as a populate does: `ValueAs<type>(GetObservationValue('<concept>'))`
  (repeat slot kept), `GetConditionValue` for a Condition, the new
  `GetEncounterObservationCodings` (one Coding per ticked option) for a select_multiple, and the
  source's own populate read for a populate node. The concept is the extraction's
  (`save`, else `name`).
- **Expression.** The FHIRPath operand reads `%resource.item.where(linkId='enc_<linkId>').answer`;
  every operator works unchanged (same type, same answer shape). A calculate mixing this form's
  items and earlier ones stays live FHIRPath; one reading only earlier ones still goes to CQL.
- **Recorded.** A carried node is extracted even when its concept type would not persist it (a
  calculate such as `infant` or `age_in_months`): `build_extraction_rule(carried=True)`, saved
  false included (`carried_status`), as the later form reads the latest. Populate nodes are still
  never re-recorded.
- A reference to a *later* process still reads nothing (the value does not exist yet).

## Tests

`tests/test_fhir_cross_questionnaire_reads.py` on `tests/data/projects/cross_reads`
(registration: select `sex`, integer `age_months`, calculate `infant`; history: relevances on
them and a calculate mixing `cough_days` with `age_months`):

- no FHIRPath of the history Questionnaire names a `linkId` outside it;
- `enc_sex` (choice, `ValueAsCoding`), `enc_age_months` (integer), `enc_infant` (boolean):
  hidden, `initialExpression` on the encounter read;
- the relevances and the mixed calculate read the carry items;
- the registration StructureMap records `infant`.

All fail on develop. The CQL translates (cql-to-elm 3.12). Full suite: 2408 passed.

Global ALMANACH (global-almanach#137, OpenSRP, `OPENSRP_APP_ID=bkm`): 0 of 2190 FHIRPath
expressions read another form (678 before); 430 carry items (319 boolean, 54 string, 23
choice, 21 integer, 12 decimal, 1 select_multiple); the 31 libraries translate; no carry reads
an unrecorded concept (the 193 remaining unpersisted warnings are the after-test interventions'
reads of `child` / `yi`, as before).

Not verified on a device: fhircore `$populate` filling the carry items (needs the encounter id,
tricc-ab's CDSS auto-encounter port), a list result filling the repeating carry.
