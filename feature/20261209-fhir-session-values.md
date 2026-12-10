<!-- rfc: slug=fhir-session-values -->

# FHIR: values passed between the forms of a visit are read from the visit's responses

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Approved (2026-12-09, in conversation) |
| **Branch target** | `feature/fhir-session-values` → `develop` (on top of `fix/opensrp-duplicate-questionnaire-extensions`) |
| **Scope**         | `FHIRStrategy` → `OpenSRPStrategy`, `converters/fhir/questionnaire_item_mapper` |
| **Related**       | `fix/20261208-fhir-cross-questionnaire-reads.md` (the carry item this changes), `fix/20261209-fhir-populate-derived-not-recorded.md` (generated values are computed again, unchanged), fhircore-bkm `feature/session-launch-context` (the app side) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

A visit in the openSRP app is a chain of forms (registration, history and physical, testing, …).
Some values only exist to steer the rest of the visit: an End ("refer now", "jump to test") must
hide the rest of the intervention, and a calculate of one form ("infant") decides what a later
form asks. Today such a value has to be saved as an Observation in the EMR so the next form can
read it back, which writes data that is not health data into the patient record. Ends do not work
at all in FHIR: they produce no value, so nothing is hidden after them.

### What changes for an author

- An End hides the rest of the intervention as in the XLSForm / CHT output: an End sending to a
  process hides the activities of the earlier processes after it, an End without process (or
  `pause`) hides everything after it, in its own form (the activities after it) and in the later
  forms.
- A value of an earlier form of the visit is read from that form's saved response. A calculate
  that is only read by a later form is no longer saved as an Observation. Questions, diagnoses and
  calculates saved to a concept are recorded as before.

### Out of scope

- The CHT / XLSForm output (already right).
- Values read by CQL (populate-derived values, decision tables): CQL cannot read the visit's
  responses; a calculate a later form reads through CQL stays recorded as today.
- A visit spread over several Encounters.

---

## Part II — Technical specification

### 1. Design

**The app gives each form the visit's responses.** A Questionnaire that reads them declares the SDC
launch context `session` (`sdc-questionnaire-launchContext`, code `session` of
`http://hl7.org/fhir/uv/sdc/CodeSystem/launchContext`, type `Bundle`). The app (fhircore-bkm)
passes the completed QuestionnaireResponses of the visit Encounter, most recent `authored` first.
android-fhir accepts any launch-context code and exposes it as `%session` to `initialExpression`,
`calculatedExpression` and `enableWhenExpression` (checked with tests on the SDK and the app).

**Reading a value of an earlier form** (`FHIRStrategy._encounter_carry_item`): the hidden carry item
`enc_<linkId>` reads it once at populate with a FHIRPath `initialExpression`
(`session_answer_fhirpath`):

```
%session.entry.resource.where($this.questionnaire = 'Questionnaire/<id>'
    and $this.repeat(item).where(linkId = '<linkId>').answer.exists())
  .first().repeat(item).where(linkId = '<linkId>').answer.value
```

- "Earlier" is the process order (`PROCESS_ORDER`): the source form is saved before this one opens.
- `$this.questionnaire`: in the form a bare `questionnaire` is the current Questionnaire.
- The app saves `QuestionnaireResponse.questionnaire` as `Questionnaire/<id>`.
- The most recent response that answers the item wins (a form filled twice).
- Populate nodes and populate-derived calculates keep their CQL read; a value of a later form
  keeps the CQL read too.

**Not recorded**: the carry no longer forces the extraction (`_carried_link_ids`) of a value read
this way. `_cql_node_reference` still adds a value it reads through CQL (`_is_session_value`). A calculate
whose references are all in earlier forms stays CQL (`initialExpression`): preferring FHIRPath for
it broke what FHIRPath does not translate (`DiagnosisList` gave a bare `.answer`, which crashed
android-fhir in Treatment). `_prune_unused_hidden_calculates` keeps an item a later form reads from
its form (`_session_reads`).

**Inherited values** (`GET_INHERITED_VALUE`, a concept with several versions): a version of an
earlier form is read through its carry item like any other value, and unioned newest-first with
the versions of the form. Before, a value whose versions were all in earlier forms could not be
written in FHIRPath and the whole relevance was dropped, the item always shown (98 Global ALMANACH
Treatment items: a chickenpox child got the diarrhoea and malnutrition advice).

**Ends**:

- `TriccNodeType.end` is a hidden boolean item (`NODE_TYPE_TO_FHIR`, `CALCULATE_NODE_TYPES`); its
  `calculatedExpression` is the condition to reach it (the shared `get_node_expressions`).
- It stays in its activity's section: when the activity is not shown the item is absent from the
  response, which reads as "not reached". At the top level it would lose the activity's
  condition: Global's "tests ordered" End is a constant `true` inside the tests activity.
- `_end_skip_expression` applies the XLSForm group rule (`get_process_skip_expression`) with an
  explicit order, as the FHIR walk does not follow the process order: an End of a form of process S
  sending to T (none / `pause`: the end of the intervention) hides the activities of a process P
  with S ≤ P < T; when S = P, only the activities after the End's activity (Questionnaire order).
- `_end_gate` adds "not (End is true)" to the relevance of every item of a top-level activity, and
  of every called activity's group (its items are gated through it). An End is never gated.

### 2. Validation and errors

- None new. A Questionnaire without a session read has no launch context (unchanged).

### 3. Tests

`tests/test_fhir_session_values.py` on `tests/data/projects/session_values` (registration with an
End without process and a calculate `infant`; history with an End to `diagnostic-testing`, then a
second activity; testing):

- the later forms declare `session`; `enc_infant` / `enc_end_refer` read `%session` from the
  registration Questionnaire id; no CQL define for them;
- `infant` is not extracted (registration StructureMap); the questions are;
- `end_refer` / `end_test` are hidden boolean items with a `calculatedExpression`, never gated;
- history and testing items are gated by `enc_end_refer`; the feeding activity (after the End to
  testing) by `end_test`; the history activity and testing are not gated by `end_test`;
- the FHIRPath read evaluates (fhirpathpy) on a Bundle of two responses: the most recent wins.

### 4. Phases

1. tricc (this spec).
2. fhircore-bkm: load the session Bundle for a Questionnaire declaring `session`; key the launch
   context map by name; link every form's response to the visit Encounter.
3. Global ALMANACH on app.vhw.gov.ls: rebuild, upload, test on the emulator.

---

## Open questions

None.

## Decisions

- 2026-12-09: route A (FHIRPath through a `session` launch context) rather than a CQL helper: no
  on-device CQL compile, and FHIRPath's `repeat(item)` reaches nested items (desk checks of both
  routes).
- 2026-12-09: End items stay in their activity, not at the top level (as XLSForm calculates are):
  an End's value is "reached", and an End of an activity that is not shown must read false;
  absent reads as empty, so "is not true" holds. The other values are read where they are too.
