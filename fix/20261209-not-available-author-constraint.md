<!-- fix: slug=not-available-author-constraint -->

# A "not available" checkbox drops its author's constraint; YAML questions drop every constraint

| Field             | Value                                                                       |
| ----------------- | --------------------------------------------------------------------------- |
| **Status**        | Implemented                                                                 |
| **Approved**      | 2026-12-09, in conversation                                                 |
| **Branch target** | `fix/not-available-author-constraint` → `develop`                           |
| **Scope**         | `visitors/tricc` (not-available coupling), `converters/drawio_type_map`, `strategies/input/yaml` (`YamlNode`) |
| **Related**       | global-almanach #135 (CHE.B6.DE20), `fix/20261204-not-available-single-option.md` |

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH, `L2/common/measurements.drawio`: "MUAC cannot be measured" (`CHE.B6.DE20`, a
not-available checkbox) has the constraint `"select_length_height" != 'no_height_no_weight'`
with the message "You have not entered either height or MUAC…". The form has

```
CHE_B6_DE20  constraint = coalesce(${CHE_B6_DE19},'')=''
             constraint_message = Cannot be selected with a value entered above
```

The author's constraint and message are gone, without a word in the log: the draw.io type map does
not read `constraint` / `constraint_message` on a not-available node, and the coupling would replace
them anyway. In the same project as
YAML (`global.tricc`), `constraint` / `constraintMessage` on any question are not read at all:
`YamlNode` has no such fields and unknown keys are ignored, although DrawTRICC writes them
(`schema/activity.ts`).

### Who is affected

- Every output, both inputs: a not-available node's own constraint is replaced by the coupling
  constraint (value above empty).
- YAML input: every question constraint (`$this` checks, cross-question checks).

### Expected vs actual

| Input | Expected | Actual |
| ----- | -------- | ------ |
| not-available with `constraint: "\"height_choice\" != 'none'"` | `coalesce(${muac},'')='' and ${height_choice}!='none'`, author's message | `coalesce(${muac},'')=''`, generic message |
| not-available without constraint | `coalesce(${muac},'')=''`, "Cannot be selected with a value entered above" | same (unchanged) |
| YAML `select_one` with `constraint: "$this != 'other'"`, `constraintMessage` | `.!='other'` and the message | no constraint |

### How to reproduce

`tests/data/yaml/not_available_constraint.yaml` → `XLSFormCHTStrategy`, rows `muac_na` and
`height_choice`.

---

## Part II — Fix

- `visitors/tricc.py` (not-available coupling): when the node already has a constraint
  (an operation or a reference), the coupling constraint is joined to it with `and`, and the
  author's message is kept (the generic message only fills an empty one). Without a constraint
  the behaviour is unchanged.
- `converters/drawio_type_map.py`: the not-available entry reads `constraint` and
  `constraint_message`, like the other questions.
- `strategies/input/yaml.py`: `YamlNode` reads `constraint` and `constraint_message`
  (`constraintMessage`, DrawTRICC's key, accepted), and every question type (integer, decimal,
  quantity, text, select_one, select_multiple, select_yesno, not_available) passes them to the
  node. `load_expressions` already parses the constraint as CQL (`$this` is the answer, `.`
  in XLSForm).

Note for authors: a constraint creates a dependency like a relevance. A constraint that reads a
question asked later makes a loop (`Stashed node list was unchanged`); put the check on the later
question (what #135 does: on CHE.B6.DE20, not on select_length_height).

### Tests

`tests/test_not_available_options.py`: `test_cht_not_available_keeps_the_author_constraint` and
`TestNotAvailableDrawioConstraint` (both fail before the fix), `test_cht_not_available_without_constraint_keeps_the_default_message`.
