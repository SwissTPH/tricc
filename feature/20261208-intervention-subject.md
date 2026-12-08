# Intervention subject: who or what an intervention is about (Patient, Location, …)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-08, RFC #171) |
| **RFC**           | SwissTPH/tricc#171 |
| **Branch target** | `feature/intervention-subject` → `develop` |
| **Scope**         | `models` (`TriccInterventionConfig`), `FHIRStrategy` → `OpenSRPStrategy` |
| **Related**       | SwissTPH/tricc-frontend#129 (same slug): the editor reads, edits and saves `subject` (mirror into `tricc-frontend/feature/` on approval). `feature/20260915-intervention-start.md` (starts), `fix/20261208-pd-condition-identifier.md` (Start care, `available-care`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

Every intervention is exported as if it were about a patient. Global ALMANACH has a
**Service delivery point** intervention that records the characteristics of a facility (malaria
risk, HIV risk, tests available). On the openSRP app it is offered in a child's **Tailored care**
next to the sick child form, because nothing says it is about a location. Its forms are also
declared as Patient forms.

### What changes for an author

- An intervention can say what it is about: `subject: Location` in `tricc.yaml` (default
  `Patient`, so existing projects do not change).
- On openSRP, Tailored care on a patient's profile lists only the interventions about a
  patient; the facility intervention is opened from a location instead.

### Out of scope

- The app side (listing by subject, opening from a location profile): the openSRP app
  (fhircore) does it; this RFC only gives it the information.
- CHT and ODK: the subject does not change their output yet (CHT already makes facility
  forms as contact forms).
- Several subjects for one intervention.

---

## Part II — Technical specification

### 1. Design

**Format.** `tricc.yaml` intervention key `subject`: a FHIR resource type of the
PlanDefinition `subject` binding (`Patient`, `Location`, `Organization`, `Practitioner`,
`Group`, `Device`), case-insensitive, default `Patient`.

**Model.** `TriccInterventionConfig.subject: str = "Patient"`, normalised to the FHIR spelling.

**FHIR / OpenSRP.**

- Intervention PlanDefinition: `subjectCodeableConcept` =
  `{coding: [{system: "http://hl7.org/fhir/resource-types", code: <subject>}]}`, always (also
  `Patient`, so a client can filter without a default).
- Questionnaires: `subjectType = [<subject>]` (today always `["Patient"]`:
  `FHIRStrategy` sets it, `OpenSRPStrategy.ensure_opensrp_questionnaire_fields` forces
  `Patient`).
- The start condition and the Task actions do not change.

### 2. Validation and errors

- `E_INTERVENTION_SUBJECT`: a `subject` that is not one of the allowed types.

### 3. Tests

- `tests/test_project_config.py`: default `Patient`, `location` normalised to `Location`,
  an unknown type refused.
- `tests/test_strategies/test_opensrp_strategy.py`: the PlanDefinition carries
  `subjectCodeableConcept`, the Questionnaires `subjectType` of the subject; a default project
  stays `Patient`.

Implemented: `TriccInterventionConfig.subject` (`INTERVENTION_SUBJECTS`),
`FHIRStrategy.intervention_subject()`, the PlanDefinition `subjectCodeableConcept` and
`Questionnaire.subjectType` in `OpenSRPStrategy`; documented in `docs/tricc.yaml.template`.

### 4. Phases

1. tricc_oo FHIR / OpenSRP (this RFC); tricc-frontend reads and writes the key (its RFC).
2. Later, if needed: CHT / ODK use of the subject.

---

## Open questions

None.

## Decisions

- 2026-12-08: Approved by the user. The key is `subject`; the allowed values are the FHIR
  PlanDefinition subject types (Patient, Location, Organization, Practitioner, Group, Device).
