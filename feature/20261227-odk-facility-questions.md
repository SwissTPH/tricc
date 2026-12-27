# ODK: facility retrievals asked at the start of the form

| | |
|---|---|
| **Status** | Implemented (2026-12-27) |
| **Requested** | Patrick Delcroix, 2026-12-27, in the Global ALMANACH ODK build |
| **Related** | feature/20261109-project-retrievals.md, feature/20261201-logic-library-retrievals.md, fix/20261206-cdss-encounter-read-rows.md |

## 1. Problem

A retrieval of context `facility` (`GetFacilityValue('<concept>')`, catalogue function `FacilityValue`) reads a value
recorded on the facility: FHIR reads the Location / Organization, CHT the contact summary. A plain ODK form
(`XLSFormStrategy`) has no facility record, so the build stopped with `TriccRetrievalError: ... XLSFormStrategy has
no mapping for function FacilityValue (context facility)`. The Global ALMANACH uses 8 of them (malaria risk, HIV
risk, pulse oximeter available, ...).

## 2. Behaviour

On `XLSFormStrategy` only (`ASKED_RETRIEVAL_FUNCTIONS = ("FacilityValue",)`; CHT sets `()` and keeps reading the
contact summary), each used facility retrieval is a question, not a hidden calculation:

- in a first page of the form, `begin_group facility_values` (`field-list`, label "Facility"), before every other
  row, including "Values recorded earlier";
- named `r_<name>` like the calculation it replaces, so every expression reading `"#<name>"` reads the answer;
- labelled with the display of the concept it reads (`@retrieval.reads`), else the retrieval's label;
- typed like a re-asked populate (`_populate_question_type`): a `select_one` of the answers of the select that
  records the concept in any intervention of the project (typically the facility intervention), yes / no for a
  boolean, else by data type (`text` when unknown); a coded concept no select of the project asks is a `text`
  question, with a warning naming the retrieval;
- not required, no relevance.

The answers are read on first use: `runner.project_select_answers` loads (does not link) each intervention's
activities once and merges their `select_option_codes`, reusing those already read for `requires`.

## 3. Not in this change

Keeping facilities as an ODK Entity list (one entity per facility, picked at the start, "new facility" creating
one) is left to a later change built on the facility intervention.

## 4. Tests

`tests/test_odk_facility_questions.py` on `tests/data/projects/odk_facility_questions`: the first page holds the
three facility questions and no calculation; the malaria risk is a `select_one` with the facility intervention's
answers and the concept's display; a boolean is yes / no, a string is text; an expression reads
`${r_malaria_risk}`; CHT still reads the contact summary.

## Decisions

- Only `FacilityValue` is asked: other contexts (patient, practitioner, location, history) keep their current
  behaviour on plain XLSForm.
- The questions are not required: an ODK user may not know a facility value; the logic treats an empty answer as
  it treats a missing record.
