# Bug: a `not_available` box without option rows writes an empty choice list

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-04, in conversation; issue / PR to open) |
| **Branch target** | `fix/not-available-single-option` → `develop` |
| **Scope**         | `visitors/tricc` (`get_select_not_available_options`, `assign_not_available_parent`), `converters/xml_to_tricc` (`add_tricc_base_node`), `YamlStrategy`, `serializers/xls_form` (`get_xfrom_trad`) |
| **Related**       | `feature/20260902-not-available-title-options.md` (its "no invented option" rule is reversed for boxes without option rows; option rows are unchanged) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

A "not available" box is the opt-out next to a measurement ("Unable to perform respiratory
rate at this time?"). It is normally drawn as one box: its text is the one choice, with no
question text above it. Since September such a box was written as a single-choice question
with no choices: the CHT validation rejects the form ("List name not in choices sheet"). The
Global ALMANACH child and young-infant forms have three such boxes (respiratory rate, weight,
oxygen saturation).

In a YAML project the box was also not tied to the measurement before it: it was offered even
when a value was entered, and the measurement stayed required.

### What changes for an author

- A box without option rows: its text is the one choice (stored as `1`), the question has no
  text. As before September.
- A box with option rows (a title and several reasons): unchanged.
- YAML: the box opts out of the question its arrow comes from, as in draw.io: offered only while
  that question is empty, and required then.

---

## Part II — Technical specification

### 1. Cause

`44b089c` replaced the legacy option of `get_select_not_available_options` with an empty
`options` when the box has no `select_option` children (draw.io), and the YAML reader never
created one. `XLSFormStrategy` writes `select_one <list_name>` with no row in `choices`.

`YamlStrategy` never set `TriccNodeSelectNotAvailable.parent`, so `load_calculate` skipped the
coupling (relevance `parent empty`, `required`, `constraint`).

### 2. Fix

- `get_select_not_available_options(node, group)`: one option `1` labelled with the box text; the
  question label is cleared. Used by `add_tricc_base_node` (no children) and `YamlStrategy`
  (no `options`).
- `get_xfrom_trad`: a not_available question with no label gets the strategy's empty label
  (`NO_LABEL` in CHT, `---` in ODK).
- `assign_not_available_parent(activity)`: the parent is the source of the incoming edge.
  draw.io still stops when a box has none; `YamlStrategy` logs an error.

### 3. Tests

`tests/test_not_available_options.py`: a box without children (draw.io, YAML) has the one option
`1` with the box text; the YAML box's parent is `weight`; both YAML fixtures build in CHT with
their choices, the relevance and constraint `coalesce(${weight},'')=''`, and the legacy one
`NO_LABEL`. The five fail on `develop`.
