# FHIR output: an expression reads a question of another form, so it is always empty

| Field | Value |
|-------|-------|
| **Status** | Implemented |
| **Approval** | Approved (2026-11-18, in conversation: "run the test and fix issues") |
| **Branch target** | `develop` |
| **Scope** | `FHIRStrategy` → `OpenSRPStrategy` |
| **Related** | `fix/20261117-fhir-boolean-zscore-display-types.md`, `fix/20260824-fhirpath-nested-item-path.md`, `fix/20260820-opensrp-inherited-value.md`, `tests/uat/README.md` |
| **Origin** | UAT export checks on the global Almanach child package (`OpenSRPStrategy`): 670 expressions in 5 of 6 Questionnaires read an item of another Questionnaire. |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

A condition or calculation in one form that uses an answer given in an earlier form of the
same visit (age from registration in *Diagnostic Testing*, danger signs in *Dispense
Medications*) never sees that answer: the question it shows stays hidden, the calculation
stays empty. In the global child package, 670 expressions were affected: 252 in
*Diagnostic Testing*, 883 in *Dispense Medications*, 114 in *Determine Diagnosis*, …
(counts before deduplication).

### Who is affected

Every OpenSRP / FHIR package whose logic crosses process boundaries, i.e. any CPG with more
than one process.

### Expected vs actual

| | Expected | Actual |
|---|---|---|
| Relevance in form B on an answer of form A | reads A's recorded answer | reads `%resource.item.where(linkId=<A's item>)` in B's response: no such item, always empty |

### How to reproduce

`tests/data/yaml/cross_questionnaire_reference.yaml`: *breathing* (history-and-physical) is shown
when `age_months < 2`, `age_months` is asked at registration. The exported `enableWhenExpression`
read `%resource.item.where(linkId='start_registration').item.where(linkId='age_months')`.

### Out of scope

Values the other form computes but does not record (a hidden calculate it neither extracts nor
reads) cannot be read back; the build log warns about them (`populate … reads concept …, which
no form of this project records`).

---

## Part II — Fix

### Root cause

`_item_path_for_link_id` (`tricc_oo/strategies/output/fhir_form.py`) looks the item up in the
current Questionnaire and, when it is not there, falls back to its path in **any** other
Questionnaire. The path is right, the response is not: a QuestionnaireResponse only holds its
own Questionnaire's items.

### Fix approach

* When an answer reference (`get_tricc_operation_operand_fhirpath`) names a node whose item is
  only in another Questionnaire, `_import_item` adds a hidden copy to the current one: same
  `linkId` and type (`repeats` kept), `questionnaire-hidden`, and a CQL `initialExpression`
  `Import_<linkId>` reading the value the other form recorded (the node's Observation accessor,
  or `GetConditionValue` for a Condition), converted to the item type like the other defines.
  The expression then reads the local copy at the root path.
* The copy is not extracted again (no node, no extraction rule).
* Lookups that find "the" item of a node (`_segment_for_item`, `_find_item_anywhere`) skip
  import copies, so a node's own expressions, types and extraction stay on its real item.
* Import copies are pruned like hidden calculates when nothing reads them (any type), their
  `Import_*` defines with them, and they do not keep an otherwise empty Questionnaire
  (`OpenSRPStrategy.is_questionnaire_empty`).
* Values read through an import are added to the "populate reads a concept nobody records"
  warning.

### Tests

* `tests/test_strategies/test_fhir_cross_questionnaire_reference.py` (2 of 3 fail before).
* UAT export checks (`tests/uat`, `item-path`) on the global child package: 670 → 0; all 7 CQL
  libraries translate on HAPI 8.12.

### Acceptance criteria

* No `%resource.item.where(linkId=…)` chain of an exported Questionnaire names an item missing
  from that Questionnaire (UAT check `item-path`).
* The source form's item keeps its expressions and extraction.
