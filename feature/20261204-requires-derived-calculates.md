# Required interventions: derived calculates are computed again

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-04, in conversation; issue / PR to open) |
| **Branch target** | `feature/requires-derived-calculates` → `develop` (on `feature/version-inheritance-at-export`) |
| **Scope**         | `converters/requires` (`derived_calculates`, `build_derived_copy`, `build_required_reads`), `runner` (`required_intervention_concepts`, `required_intervention_derived`, `run_grouped_export`, `load_input_project`), `models` (`TriccIntervention.required_derived`) |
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
- A calculate the required form gets from its flow only (drawn without a formula: true when the
  form reaches it) cannot be worked out again. The build says so (`W_REQUIRES_FLOW_CALCULATE`,
  naming it): give it a concept type so the first form saves it, or write its formula.
- When the required form draws the same calculate with several formulas, the last one is used
  (`W_REQUIRES_DERIVED_VERSIONS`).

### Out of scope

- Saving such calculates to the record instead: an author's choice (a concept type).
- Replaying the required form's flow for calculates drawn without a formula.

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

### 2. Validation and errors

- `W_REQUIRES_DERIVED_VERSIONS`: a derived calculate drawn with several expressions; the last one
  is copied.
- `W_REQUIRES_FLOW_CALCULATE`: derived calculates drawn without an expression, read here; the
  reader still waits (the build stops on it as before), the warning names them.

### 3. Tests

`tests/test_requires_derived_calculates.py` on `tests/data/projects/requires_derived_calculates/`
(`first` computes `age_in_months` and `age_in_days` from the age answers; `after` requires it and
reads `age_in_days`): the chain is computed again from the encounter reads (CHT); a drawing in the
later form is a later version; the first form is unchanged; a flow calculate is reported.

Global ALMANACH: the after-test forms compute the ages, z-scores and text calculates again; the
build then stops on calculates the child form gets from its flow (`test_malaria`, `che.referral`,
…), named by `W_REQUIRES_FLOW_CALCULATE`: a content fix (concept types).

---

## Decisions

- 2026-12-04: computed again in the later form (option 2), not saved by the first one.
- 2026-12-04: a copy is the first version, as an encounter read; a drawing in the later form is a
  later version.

## Open questions

None.
