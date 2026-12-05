# Required interventions: derived calculates are computed again

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-04, in conversation; phases 1 (XLSForm / CHT) and 2 (FHIR / OpenSRP); issue / PR to open) |
| **Branch target** | `feature/requires-derived-calculates` → `develop` (on `feature/version-inheritance-at-export`) |
| **Scope**         | `converters/requires` (`derived_calculates`, `generated_calculates`, `rebuild_flow_calculates`, `build_derived_copy`, `build_required_reads`, `referenced_names`), `runner` (`required_intervention_concepts`, `_walk_required`, `required_intervention_derived`, `run_grouped_export`, `load_input_project`), `models` (`TriccIntervention.required_derived`), `converters/fhir/populate_helper` (`DERIVED_CONTEXT`), `visitors/tricc` (`load_calculate`), `XLSFormStrategy` → `XLSFormCDSSStrategy` → `XLSFormCHTStrategy` (phase 1), `FHIRStrategy` → `OpenSRPStrategy` (phase 2) |
| **Related**       | `feature/20261125-requires-and-implied-retrievals.md` (§1, §2: a required intervention provides its inputs and persisted calculates, read from the encounter as the first version; this adds the calculates it does not persist). `feature/20261204-version-inheritance-at-export.md` (the Global ALMANACH forms reach the after-test forms with it). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

A visit can be split into forms: the Global ALMANACH child consultation, then an "after tests"
form that requires it. The later form reads values of the first one as if it had collected them
(`requires`). That works for answers and for calculates the first form saves to the record. A
calculate the first form only works out, such as the age in months from the age answers, or a
z-score, is not saved: the later form waited for it for ever, and the build stopped without
saying why.

### What changes for an author

- A later form can read a calculate the required form works out without saving it. The later
  form works it out again, with the same formula, from the answers it reads from the visit.
  A calculate that reads other such calculates brings them along.
- If the later form draws the same calculate too, the required form's value is the first one and
  the drawing in the later form is a later version, as for answers.
- A calculate the required form gets from its flow (drawn without a formula: true when the form
  reaches it, e.g. "test malaria") is rebuilt: its value is worked out again from the saved answers
  and classifications, with the conditions that lead to it in the first form. Every value those
  conditions read must be retrievable (saved, or itself worked out again); otherwise the build says
  which one is not (`W_REQUIRES_FLOW_CALCULATE`).
- What TRICC adds to the first form is carried over the same way: the confirmed classification
  (`final.<code>`) is worked out from the accept / reject answer and the manual classifications.
- A value used only in a text (`{ds_vitA}` in a note) counts as read.
- A condition on an answer of a required question (`[Less than 1 month ago]` on the date of the
  last vitamin A) works: the answer read from the visit knows the question's options.
- An option code written with double quotes and compared with a select (`"vita_last" = "gt_1m"`)
  is the answer code: also on the answer read from the visit, and also when an option of a
  multiple-choice question has a value of the same name (`"rash" is true` still reads that one).
- A later form that only uses classifications of the form it requires (no classification of its
  own) gets no "classifications" page.
- CHT: the task that opens the later form (built for `start: on: follow_up`) copies the values it
  requires from the first form's report into the contact inputs the form reads.
- FHIR / OpenSRP: each value carried over is in every section (segment) of the later form that
  reads it.
- When the required form draws the same calculate with several formulas, the last one is used
  (`W_REQUIRES_DERIVED_VERSIONS`).

### Out of scope


- Saving such calculates to the record instead: an author's choice (a concept type).
- The order of the later form's own pages (Global ALMANACH `child_after_test`: its treatment pages
  then wait for each other; a separate issue).

---

## Part II — Technical specification

### 1. Design

- `requires.derived_calculates(project)`: the named `TriccNodeCalculate` nodes of the loaded
  (unlinked) required intervention that `concept_mapper.classify_extraction` does not persist,
  by name, in page order. Populates are left out.
- `runner.required_intervention_concepts` fills a second cache, by intervention, with them while
  it loads the required intervention for `provided_concepts`;
  `required_intervention_derived(intervention, derived)` merges them over `requires`. The runner
  passes them through `run_grouped_export` and `load_input_project` to
  `TriccIntervention.required_derived`.
- `requires.build_required_reads` (hung on the start page by `attach_library_calculates`): each
  derived name the intervention references, and not provided by the encounter, becomes a
  free-standing `TriccNodeCalculate` copy of the last drawing with an expression
  (`build_derived_copy`: same name, label, datatype, deep copy of the expression with its
  references unresolved). The names the copy reads are referenced in turn: provided ones become
  encounter reads, derived ones copies, until none is left. A name with no drawing with an
  expression is listed in `W_REQUIRES_FLOW_CALCULATE`.
- The copies are hung after the encounter reads, before the library calculates: each is the first
  version of its name.
- **Walk** (`runner._walk_required`): the required intervention is also linked and walked once
  (`load_input_project`, with the decision tables; a failure is logged and skips what follows). From
  the walked project:
  - `walked_provided_concepts`: the inputs the walk generates (`pre_final.<code>`,
    `tricc.manual.diag`) are provided too;
  - `generated_calculates`: calculates the walk generates (`final.<code>`), not persisted, are
    templates, their expression written with names (`_named`);
  - `rebuild_flow_calculates`: for each flow calculate (`flow_calculate_names`: no drawing with an
    expression), the OR of each drawing's reach expression (`get_node_expressions`), written with
    names: a question, diagnosis or named calculate / populate by its name (the reading intervention
    resolves it to its own last version), an option by its code, an activity, its start or an
    unnamed flow node by its own reach expression, a reference to the calculate itself (an
    inherited version) dropped. A node kind with no name and no reach expression leaves the name out
    (`E_REQUIRES_NOT_RETRIEVABLE`, logged), so it stays a flow calculate.
- A rebuilt flow calculate is a **derived populate**: `TriccNodePopulate(context="derived")` with
  the rebuilt `expression`. A populate of the required form (patient, encounter, history read) is
  copied as it is.
- `referenced_names` also counts the names display texts interpolate (`TriccText.names()`).
- `select_option_codes`: option label -> code of each select of the required intervention, kept
  by the runner (`required_intervention_option_codes`, `TriccIntervention.required_option_codes`);
  `build_encounter_read` gives them to the read (`TriccNodePopulate.option_codes`), and
  `get_option_code_from_label` falls back to them, so `"concept[label]"` resolves on an encounter read.
- `process_operation_reference`: `_compared_option_codes` lists the names an `EQUAL` / `NOTEQUAL`
  compares with a select that has them as options (a `TriccNodeSelect`, or an encounter read's
  `option_codes`); they skip the node lookup (which would find the boolean calculate of a
  select_multiple option) and resolve as the option (the read: `TriccStatic(code)`). Global ALMANACH
  writes option codes with double quotes so the frontend CQL parser resolves them.
- `BaseInputStrategy.execute_linked_process` builds the determine-diagnosis activity only when the
  form proposes a classification (`unique_diags`): with anchors only, its manual classifications
  `select_multiple` had no option (invalid XLSForm, a crash in `get_datatype`), and the anchors read
  the `final.<code>` carried over.

**Outputs.** A derived populate is computed, not read:

- `load_calculate` keeps its expression (no `resolve_populate_reference` accessor).
- XLSForm / CDSS / CHT (phase 1): not a form input (`export_inputs`); written as a `calculate` row
  from its expression, `number(…)` for a boolean, like a calculate (`generate_xls_form_export`,
  `get_xfrom_trad`).
- CHT task (the populate layer of CHT): `XLSFormCHTStrategy.link_follow_up` passes the follow-up
  form's encounter reads (`_follow_up_contact_names`: its `required_read_nodes` read through the
  inputs group) to `get_task_js`, which lists them as `REQUIRED_DATA` and, in `modifyContent`, sets
  `content.contact` to the contact with those fields copied from the report (`injectDataFromForm`):
  the form reads them as `../inputs/contact/<name>`. Before, they were only copied to the top of
  `content` (`inputs/<name>`, a field the form does not have).
- FHIR / OpenSRP, several segments: the start page the carried values hang on is in no segment
  Questionnaire. `FHIRStrategy._carried_segments` maps each carried value to the segments whose
  nodes read it (expressions and texts, by name or node; through the values carried values read),
  and `generate_base` / `generate_calculate` run once per segment for it (`_segment_override`):
  each segment gets the hidden item and its own `Calc_` define. A carried value nobody reads keeps
  the default segment.
- FHIR / OpenSRP (phase 2): `FHIRStrategy.generate_calculate` converts its expression to CQL
  (`convert_expression_to_cql`) as the main library's `Calc_<name>` define, over the Helper's
  encounter-read defines, and sets it as the item's `initialExpression` (computed once at
  `$populate`: the populate layer); the item is typed from the expression (a hidden `boolean` for a
  flow calculate). A reference to it, and the boolean / item-type checks on operands, treat it as a
  computed node (`_read_populate` is false), so readers use its `Calc_` define, not a Helper read.

### 2. Validation and errors

- `W_REQUIRES_DERIVED_VERSIONS`: a derived calculate drawn with several expressions; the last one
  is copied.
- `W_REQUIRES_FLOW_CALCULATE`: calculates drawn without an expression, read here, that could not be
  rebuilt (the required intervention does not build, or a node in their reach cannot be named); the
  reader still waits, the warning names them.
- `E_REQUIRES_NOT_RETRIEVABLE` (logged): why a flow calculate was not rebuilt.

### 3. Tests

`tests/test_requires_derived_calculates.py` on `tests/data/projects/requires_derived_calculates/`
(`first` computes `age_in_months` and `age_in_days` from the age answers; `after` requires it and
reads `age_in_days`, the flow calculate `young_infant` and the classification `dx_young`): the
chain is computed again from the encounter reads (CHT); a drawing in the later form is a later
version; the first form is unchanged; `young_infant` is rebuilt from `p_age_months`;
`final.dx_young` from `pre_final.dx_young` and `tricc.manual.diag`. OpenSRP: `Calc_young_infant`
reads `Helper."@p_age_months…" < 2` and is the `young_infant` item's `initialExpression`.

`tests/test_option_code_comparison.py` on `tests/data/yaml/option_code_comparison.yaml`:
`"signs" = "rash"` gives `'rash'`, not the option calculate; `"rash" is true` reads it; the
requires fixture compares `"vita_last" = "gt_1m"` on the encounter read.

Also: the CHT task module lists `REQUIRED_DATA` and, run with node next to the CHT app helpers
(`tests/data/cht/stph-extras.js`, `nools-extras.js`, copied from Global ALMANACH L4), fills
`content.contact` from a nested report; OpenSRP writes the carried values in the later form's segment (`dispense-medications`).

Global ALMANACH: the four forms build in CHT and OpenSRP (each `child_after_test` segment holds the
values it reads, e.g. `age_in_months` in the five that read it; the task modules list 166 / 56
required fields); `child_after_test` and `yi_after_test` pass
the CHT validation (ages, z-scores, `ds_vitA`, the flow calculates such as `test_malaria`,
`final.CHE.B23.*`, the options of `CHE.B17.DE01` / `CHE.B14S2.DE38`). The treatment pages had stalled
on two rhombuses reading an option of a required select.

---

## Decisions

- 2026-12-04: computed again in the later form (option 2), not saved by the first one.
- 2026-12-04: a copy is the first version, as an encounter read; a drawing in the later form is a
  later version.
- 2026-12-04: a flow calculate is not saved; it is rebuilt as a derived populate from the saved
  items, which must all be retrievable. The rebuilt expression uses names, so each resolves to the
  last version (the saved one is the "sum" of the earlier ones).

## Open questions

None.
