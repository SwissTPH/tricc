**Updated & Further Tidied Requirements Specification: OpenSRP/FHIR-Core Export Strategy (v4)**

**Project Context**  
This is the final consolidated specification for adding a new output strategy (`OpenSRPStrategy` / `FHIRCoreStrategy`) to TRICC.  
It strictly follows the “Adding a New Output Strategy” workflow from the TRICC Cline Rules (inherit from `BaseOutputStrategy`, implement `convert()` + `validate()`, register in the strategy factory, add tests + docs).  
The strategy reuses patterns, utilities, and code from `pyfhirsdc` (XLSX→FHIR pipeline) wherever possible, **especially the existing manual openMRS concept_type → FHIR resource mapping**.  
Output: FHIR SDC resources (Questionnaire, PlanDefinition, Library+CQL, StructureMap/FLM, Binary, ValueSets, CodeSystems) + FSH (FHIR Shorthand) files + a top-level `Composition` resource (with Binary manifest) that matches the exact openSRP/fhircore configuration model documented at https://github.com/opensrp/fhircore/tree/main/docs/engineering/app/configuring.

**Important clarifications applied in v4**  
- Reuse **existing openMRS mapping from pyfhirsdc** (manual per-concept mapping).  
- OCL (Open Concept Lab – spin-off of OpenMRS) is the proper long-term standard for terminology/mappings, but we stick to the pyfhirsdc manual approach for now.  
- Use **openSRP profile** for all resources (no generic Tricc profiles or custom profiles at this stage – user will refine later).  
- fhircore configuration relies heavily on a top-level `Composition` + `Binary` resources as the config manifest. Questionnaires must reference `planDefinitions` array and `cqlInputResources` (Libraries).

---

### 1. OpenSRP / fhir-core Target Requirements (Fully Clarified)

- **Questionnaire Launch & Workflow**  
  - Exactly **one FHIR `Questionnaire`** per logical “process”.  
  - `$populate` operation (CQL-based `initialExpression`) for defaults and complex calculations (support to be added to openSRP).  
  - Launched via named triggers / named events (cpg-common-process style).  
  - Questionnaires **must** reference `planDefinitions` array and `cqlInputResources` (Library IDs).

- **Orchestration via PlanDefinition**  
  - `PlanDefinition`(s) use named triggers/events (cpg-common-process).  
  - Eligibility evaluation for patient + context → list of eligible PlanDefinitions.  
  - Post-selection, openSRP loops over named-events and displays next available Questionnaire(s).  
  - Propagate `care-plan-id` between sequential questionnaires / generate CarePlan/Task.

- **Data & Logic Handling**  
  - Relevance → `enableWhenExpression` (FHIRPath).  
  - Option relevance → `answerOptionsToggleExpression` on the parent choice item (FHIRPath; true = option enabled). See `fix/20260813-option-relevance-toggle.md`.
  - Constraints → item-level rules or `questionnaire-constraint` extensions.  
  - Images → FHIR `Binary` resources.  
  - Data extraction → FLM/StructureMap per Questionnaire (driven by concept_type → FHIR resource + data_type conversion).

- **Profiles, Terminology & Extensions**  
  - **Use openSRP profile** for all resources (user will validate/refine later).  
  - Choice lists expressed as ValueSets (TRICC already generates CodeSystems → reuse and create corresponding ValueSets).  
  - Extensions created only when required by openSRP.

- **Packaging (fhircore-specific)**  
  - Top-level `Composition` resource that references **all** generated resources (required manifest).  
  - `Binary` resources for images **and** for the configuration package itself.  
  - FSH files for every resource (ensures compliance with published FHIR IGs).  
  - Folder structure and resource references must match fhircore’s expected layout (questionnaire/, structuremap/, binary/, etc.).

---

### 2. TRICC Implementation Requirements (Fully Clarified)

- **Process Detection**  
  - Reusable `get_process()` helper (graph/visitor layer):  
    - If node is `activityMainStart` → return `node.process`.  
    - If current node belongs to an activity whose root is `activityMainStart` → return root.process.  
    - Otherwise recurse on previous node/activity.  
  - Groups nodes into exactly one `Questionnaire` per process.

- **Node-Type → FHIR Questionnaire.item Mapping**  
  Reuse/extend the `pyfhirsdc/converters/questionnaireItemConverter.py` pattern and create a documented mapping table (to be added to `docs/tricc-elements.md`):

  | TRICC Node Type       | FHIR Item Type                  | Notes / SDC Extensions |
  |-----------------------|---------------------------------|------------------------|
  | primitive (integer, decimal, text, date) | `question` + `answerValueType` | Straight-forward |
  | `select_multiple`     | `choice` (checkbox)             | `answerValueSet` + display_type → SDC extensions |
  | `select_one`          | `choice` (radio)                | `answerValueSet` + display_type → SDC extensions |
  | `select_yesno`        | `boolean`                       | Native boolean (preferred for yes/no questions). No answerOption. OpenSRP visible items also get `questionnaire-choiceOrientation`=`horizontal`.
  | `note` / display      | `display`                       | display_type handling |
  | `calculate`           | `question` + `calculatedExpression` (FHIRPath, live) when refs are in-form, else `initialExpression` (CQL via `$populate`) | — |
  | All others            | Defined in full table           | — |

  - `display_type` on any node → add corresponding SDC extensions exactly as in pyfhirsdc.

- **concept_type → Target FHIR Resource Mapping**  
  - **Reuse the existing openMRS mapping from pyfhirsdc** (manual per-concept mapping).  
  - Explicit rule: `Diagnosis` → `Condition`.  
  - This mapping drives FLM/StructureMap generation, profile selection, and data extraction.  
  - Note: OCL is the future standard; manual pyfhirsdc mapping is used for now.

- **Canonical URL / Naming / ID Conventions**  
  - Base: configurable per project **or** default `https://fhir.tricc.io`.  
  - Questionnaire: `{project_id}-{process}-{resource_type}`  
  - Library / FML: `{project_id}-{resource_type}`  
  - PlanDefinition: `{project_id}-PD`

- **CQL Library Structure**  
  - One **Helper** library providing generic data access functions (e.g. retrieval of Observations/Conditions by concept name/code, age helpers, etc.). Data access happens via FHIR resources, not raw questionnaire paths.
  - **Current-encounter scoping (2026-08-12)**: the Helper library declares a top-level `parameter encounterid String default null`, populated by the client at `$populate` time. `GetObservation(Value)`/`GetRepeated(Value)`/`GetNumberOfRepeat` and the new Condition family (`GetCondition(Value)`) filter by `encounter.reference = 'Encounter/' + encounterid`, returning nothing when absent (e.g. a visit's first process). This backs an auto-attached dedup `initialExpression` on answerable Observation/Condition-typed items with no author-authored expression, so a later process in the same visit doesn't re-ask what an earlier one already captured. `group` and `display` items (notes, activity/start containers) are never given `initial`/`initialExpression` — SDC forbids it and openSRP `$populate` throws `IllegalStateException` if they appear. See `feature/20260812-intervention-order-and-dedup.md`.
  - **Repeat-aware helpers** (when `repeat != 1` on capture nodes): `GetRepeated`, `GetRepeatedValue`, `GetNumberOfRepeat` — in `repeat_helper.py`. Repeat-index metadata is written onto the extracted Observation via a real executable FML rule in the per-process extraction StructureMap.
  - **History helpers** (any-time, *not* encounter-scoped): `GetHistoryObservation`/`GetHistoryObservationValue` (renamed 2026-08-12 from `GetHistory`/`GetHistoryValue` to disambiguate from the Condition family), `GetHistoryCondition`/`GetHistoryConditionValue` — replace legacy `GetLast` / `GetLastValue`.
  - **Populate helpers**: `GetPatientValue`, `GetFacilityValue`, `GetLocationValue`, `GetPractitionerValue`, `GetEncounterValue`, `GetHistoryObservationValue` — in `populate_helper.py`, injected into the Helper template.
  - **One retrieve per resource and scope (2026-11-25)**: the Helper defines `"HistoryObservations"` / `"EncounterObservations"` and the same pair for Conditions, Procedures, MedicationRequests and MedicationDispenses (plus `"Medications"`); every Helper function reads them instead of a bare `[Observation]`, so the engine retrieves each resource once per evaluation. Timed retrievals share one `"#concept@window:records"` list per concept, scope and window; populate reads and other item defines name generated Helper defines (`"@weight"`) instead of calling Helper functions. Date reads (`LatestDate`), Procedure and MedicationRequest / MedicationDispense reads are in `repeat_helper.py` / `populate_helper.py`. See `feature/20261125-requires-and-implied-retrievals.md` §4, `feature/20261125-populate-read-date.md`, `feature/20261125-populate-medication.md`.
  - **Visit responses (2026-12-10)**: `"SessionResponses"` reads the visit's completed QuestionnaireResponses with a related-context retrieve on the visit Encounter (`[VisitEncounter -> QuestionnaireResponse]`, null-guarded on `encounterid`; a plain `[QuestionnaireResponse]` finds nothing in Patient context on the app's engine). `SessionAnswer(linkId, questionnaires)` / `SessionCodes` return the latest answer (fixed-depth item flatten, `Descendents()` does not translate); a CQL read of a value of an earlier form uses them, so such a value is never recorded as an Observation. End items hold the order of the process they send to; `MaxEnd()` is the highest one of the visit and gates the Intervention PlanDefinition's process actions (`not-skipped-<process>`). See `feature/20261209-fhir-session-values.md` (FHIRPath `%session` route) and `feature/20261210-fhir-session-cql-and-intervention-skip.md`.
  - Thin **per-process/segment** libraries that include the Helper and define named calculations (simple `define "Calc_xxx": ...` expressions, often delegating to the Helper).
  - A Questionnaire typically references only one main library (declared via the `library` element or SDC `cqlInputResources` extension).
  - Expressions in the Questionnaire use **simple define names** (e.g. `"Calc_bmi"`) with `text/cql-identifier` — but only inside `initialExpression`. `calculatedExpression` never carries CQL; it is FHIRPath referencing other Questionnaire items via nested `%resource.item.where(linkId=...)` (group path; `repeat(item)` only if the item is not on the Questionnaire). Choice membership tests read `.answer.where($this.value.code = '…').exists()`; primitives use `.answer.value`. Repeating choice (`select_multiple`) uses a parent-scoped `repeat(item)` lookup. See `fix/20260813-fhirpath-choice-answers.md`, `fix/20260824-fhirpath-nested-item-path.md`, `fix/20260824-fhirpath-select-multiple-membership.md`.
  - This design follows patterns from pyfhirsdc and WHO SMART CQL libraries.

- **Advanced TRICC Navigation**  
  - `goto`, `link_in`/`link_out`, `bridge`, multi-instance activities: already managed in the input strategy → no additional handling required.

- **Strategy Pattern Integration**  
  - New class `OpenSRPStrategy` inherits from `BaseOutputStrategy`.  
  - `convert(tricc_graph)` → directory containing JSON resources, FSH files, Composition, and Binary manifest.  
  - `validate()` checks openSRP/fhircore compatibility.  
  - Register in strategy factory; support CLI flag `-O OpenSRPStrategy`.

---

### 3. Remaining / Minor Open Aspects (Now Minimal)

1. Exact folder layout and Binary manifest details inside the Composition (final confirmation against latest fhircore docs – already largely covered).  
2. Full node-type mapping table (one-time creation; will be documented).

---

### Next Steps & Validation Checklist (Implementation-Ready)

- [x] Core FHIRStrategy + OpenSRPStrategy implemented (Questionnaire with FHIRPath/CQL expressions, CQL Library generation, StructureMap stubs, export).
- [x] `select_yesno` nodes now emit native `boolean` items (no answerOption).
- [x] OpenSRP visible boolean / yes-no items emit `questionnaire-choiceOrientation`=`horizontal`
      (`feature/20260819-boolean-choice-orientation.md`).
- [x] CQL architecture: Helper library for FHIR resource access by concept + thin per-segment libraries. Simple define names used in Questionnaire expressions.
- [x] Multi-version values (`GET_INHERITED_VALUE`): FHIRPath unions only the versions captured in the
      current Questionnaire, newest first (`(v2.answer | v1.answer).where($this.exists()).first()` +
      `.value` / `.value.code`); the item's own version contributes as `$this`; with no version in this
      process the operator raises so `generate_calculate` falls back to the CQL `initialExpression`
      (where concept-keyed Helper accessors are deduplicated rather than `Coalesce`d) and
      `generate_relevance` skips the FHIRPath-only `enableWhenExpression` instead of aborting the export
      (`fix/20260820-opensrp-inherited-value.md`).
- [x] Concept repeat: Questionnaire item extension + Helper repeat functions + FML hints (`repeat_helper.py`).
- [x] `FHIRStrategy` registered via `@register_output_strategy("FHIRStrategy")` and eager import in `strategies/__init__.py`.
- [x] One-level sections: an activity is a top-level section (split around the activities it
  calls), its relevance a hidden boolean item; optional pagination with `itemControl = page`
  (`feature/20261120-questionnaire-pages.md`).
- [x] Full StructureMap / data extraction driven by concept_type (CodeSystem `conceptType`: Symptom-Finding/Question → Observation; proposed_diagnosis → Condition provisional; AcceptDiag → confirmed/refuted; `repeat != 1` → Observation extension). One extract group per concept + repeat; versioned `linkId`s share that group and take the first non-null answer newest-first (HAPI `resolveGroupReference` requires unique group names — `fix/20260824-structuremap-duplicate-extract-groups.md`).
- [ ] Complete ValueSet generation.
- [x] Binary (images) generation — question/answer illustration images via `itemMedia`/
      `itemAnswerMedia` extensions (`contentType` + `Binary/<id>` URL) and per-image
      `Binary` resources (`fix/20260814-questionnaire-item-media.md`,
      `fix/20260818-item-media-binary-display.md`).
- [ ] Full $populate-ready wiring (Questionnaire.library declaration + properly qualified cql-identifier expressions).
- [ ] Comprehensive tests + golden CQL output validation.
- [ ] Documentation updates reflecting final CQL patterns (see this spec + user's pyfhirsdc reference implementation).

This specification (v4) is now **complete, precise, and implementation-ready**. All clarifications (including the latest on pyfhirsdc openMRS mapping, OCL note, fhircore Composition/Binary, and openSRP profile) have been ordered, cleaned, and integrated.

**Recommendation**: Create a GitHub issue titled “Add OpenSRPStrategy (FHIR-Core export)” with this spec as the description, then start with the `get_process()` utility + mapping table (these unblock everything else).  

Let me know if we should draft the PR skeleton / detailed implementation plan now or proceed directly to coding the first component!