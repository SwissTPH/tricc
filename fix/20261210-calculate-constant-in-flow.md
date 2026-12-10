<!-- fix: slug=calculate-constant-in-flow -->

# A calculate on the flow with a constant expression is true for everyone

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `feature/fhir-session-values` → `develop` |
| **Scope**         | `visitors/expression_checks` (load-time check), `BaseInputStrategy.link_project` |
| **Related**       | `fix/20261209-fhir-is-true-on-number.md` (the same kind of load-time content warning) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH, child: the after-test task was created for every child and the "tests ordered"
End was always reached (in CHT and FHIR). The Order test block, called behind the "needs a test?"
rhombus, has `test_ordered` with `calculate: "true"`.

### Who is affected

Content with a calculate drawn on the flow that carries a constant expression.

### Expected vs actual

| Expected (what the drawing says) | Actual |
| -------------------------------- | ------ |
| `test_ordered` true when the flow reaches it | true for every patient |

### How to reproduce

`tests/data/projects/constant_in_flow`: a calculate with `calculate: 'true'` behind a rhombus.

### Out of scope

- Changing what a calculate with an expression means (user, 2026-12-10: the sequence logic stays;
  an expression is the value wherever it is drawn).

---

## Part II — Technical specification

### Root cause

A calculate with an expression takes it as its value; only a calculate without one is "reached"
(its flow condition). A constant expression therefore ignores the flow it is drawn in.

### Fix approach

Rule: a `calculate` node with an incoming edge whose expression is a constant is a warning,
`W_CALCULATE_CONSTANT_IN_FLOW`, naming it; the author removes the expression so the calculate
follows the flow. Exports are unchanged.

### Code checklist

- [x] `tricc_oo/visitors/expression_checks.py`: `check_constant_calculates`.
- [x] `tricc_oo/strategies/input/base_input_strategy.py`: called in `link_project`, before the walk.

### Tests

- [x] `tests/test_calculate_constant_in_flow.py`: the warning names the constant calculate, not the
      one without expression, which follows the flow.

### Acceptance criteria

- Global ALMANACH warns for `test_ordered` (order_test) until its expression is removed; then
  `test_ordered`, `p_text` and the tests-ordered End depend on `needs_test`.

---

## Open questions

None.

## Decisions

- 2026-12-10: a warning, not a change of meaning: an expression ignoring the flow goes against the
  sequence logic, the content is fixed (user).
