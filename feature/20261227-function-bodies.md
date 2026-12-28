<!-- rfc: slug=function-bodies -->

# Calculate functions: written once where the output can, one calculate per distinct call elsewhere

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Approved (2026-12-27, in conversation); phase 1 implemented on `feature/function-bodies`, phases 2–3 open |
| **Branch target** | `feature/function-bodies` → `feature/function-registry` (SwissTPH/tricc#211) |
| **Scope**         | `visitors/calls` (`CallState.expand_function`, `function_calculate`, `function_call_key`), `runner` (`load_input_project`, `run_grouped_export`), `models/tricc` (`TriccIntervention.function_bodies`), `strategies/output/capabilities` (`Feature.FUNCTION_BODIES`), `FHIRStrategy` → `OpenSRPStrategy`, `XLSFormStrategy` → `XLSFormCDSSStrategy` → `XLSFormCHTStrategy` → `XLSFormCHTHFStrategy`, `DHIS2Strategy`, `OpenMRSStrategy`, `HTMLStrategy`, `serializers/xls_form` (`may_be_empty`), `serializers/js_expression`, `capabilities/fhir`, `capabilities/opensrp` |
| **Related** | `feature/20261125-calculate-functions.md` (SwissTPH/tricc#101: the functions, their binding and `E_FUNCTION_NOT_EXPORTABLE`); `feature/20261226-function-registry.md` (SwissTPH/tricc#211; finding 3 of its review: `function_calls` was a class flag while `function_bodies` was declared by no output); `feature/20261226-statements-from-code.md` (SwissTPH/tricc#210: features are read through `declares_feature`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

An author can write a calculate function once (`BMI(weight, height)`) and call it from many
calculates. FHIR writes the function once and calls it. The XLSForm outputs (ODK, CDSS, CHT),
DHIS2, OpenMRS and HTML copy the whole body into every calculate that calls it, so a form
calling the same function with the same answers five times computes it five times, in five
long expressions that are hard to read and to check.

### What changes for an author

- Nothing to change in the project. FHIR and OpenSRP keep writing the function once.
- In the other outputs, each distinct call (the same function with the same answers) becomes
  one hidden calculate, named after the function (`fn_bmi_1`, `fn_bmi_2`, …). Every calculate
  that makes that call reads it. A call whose arguments are all constants still becomes a
  constant.
- A call inside a branch is computed where that branch is: after the answers it reads.
- When an output cannot write a function's body, the error still names the function.
- The capability statement of FHIR and OpenSRP lists the `function_bodies` feature ("writes a
  project calculate function once and calls it").
- Later: CHT and OpenMRS will define the functions once as JavaScript (phases 2 and 3).

### Out of scope

- Sharing a hidden calculate across groups, activities or pages: a call in another group gets
  its own calculate, so it is never read where it is not computed.
- Phases 2 and 3 are specified here only; they are not implemented on this branch.

---

## Part II — Technical specification

### 1. Design (phase 1)

1. **No `function_calls` flag.** `CallState.expand_function` always wraps a non-constant
   expansion in `TriccOperator.FUNCTION_CALL` (`[expansion, TriccStatic(name), *arguments]`), so
   every output can name the function in an error. A writer that has no `FUNCTION_CALL` case
   writes the expansion: XLSForm already did (`inline_function_call`); DHIS2, OpenMRS and HTML
   (`get_tricc_operation_expression` / `_tricc_operation_expression`) and the CHT
   `context.expression` renderer (`ChtJsExpressionRenderer.render`) now do too. The class
   attributes `function_calls` on `XLSFormStrategy` and `FHIRStrategy`, the runner argument and
   `TriccIntervention.function_calls` are removed.
2. **`function_bodies` is a declared feature.** `FHIRStrategy.capabilities.features` lists
   `Feature.FUNCTION_BODIES` (inherited by `OpenSRPStrategy`). `run_grouped_export` passes
   `function_bodies=declares_feature(cls, Feature.FUNCTION_BODIES)` to `load_input_project`, which
   sets `TriccIntervention.function_bodies`; `CallState` reads it. Statements: `@tricc/capabilities-fhir`
   1.5.0, `@tricc/capabilities-opensrp` 1.4.0 (minor: a feature added).
3. **One calculate per distinct call** when the output does not declare `function_bodies`
   (`CallState.function_calculate`):
   - After folding (a `@retrieve: false` function of constants is a constant, unchanged) and
     argument hoisting (`sub_calculate`, unchanged), the call is built as a `TriccNodeCalculate`
     named `fn_<function>_<n>` (`clean_name`, lower case, `n` counted per function), with the
     `FUNCTION_CALL` as its expression, and its references resolved (`process_reference`) as a
     sub-calculate's are.
   - Its key is `(activity id, group id, function_call_key(resolved call))`.
     `function_call_key` is the lower-case function name and the argument expressions: a node by
     id (so two versions of a concept differ), a reference by name, a literal by type and value.
   - A key already seen returns the existing calculate and the new one is dropped. Otherwise the
     calculate is registered like `sub_calculate`'s (activity nodes, `calculates`,
     `processed_nodes`, `is_sequence_defined`, the node's `group` and `path_len`), inserted in
     `activity.calculates` before its first reader when that reader is one of them. Its
     `datatype` is the call's (`FUNCTION_CALL` takes operand 0's), so a reader of a numeric
     function is not cast as a boolean.
   - The call in the node's expression is replaced by the calculate (a node reference).
   - `may_be_empty` (`serializers/xls_form`) treats a hidden function calculate as possibly
     empty, as it treated the inline `FUNCTION_CALL`: a numeric reader is not wrapped in
     `number()` (fix/20261209-mixed-branch-types.md §6).
   - Relevance: the calculate is in the group of the node holding the first call, and that call
     is instantiated where the walk reaches the node, after its inputs; reuse is limited to the
     same activity and group, so a call in a branch is never read before it is computed.

### 2. Validation and errors

- `E_FUNCTION_NOT_EXPORTABLE` (unchanged code): `inline_function_call` names the function and the
  strategy when the writer cannot write the body (`NotImplementedError`, `KeyError`,
  `AttributeError`); now raised by DHIS2, OpenMRS and HTML too. FHIR's CQL side keeps its own
  check in `function_cql_defines`.

### 3. Tests

`tests/test_function_bodies.py` with the project `tests/data/projects/function_bodies`
(`Ratio(a, b)` called twice with the same arguments, once with others, once in a branch):

- only FHIR and OpenSRP declare `function_bodies`; no strategy class has `function_calls`;
- with `function_bodies` the node keeps the `FUNCTION_CALL`; without, a hidden calculate holds
  it, typed as the function's result;
- same arguments → one calculate, other arguments → another; `function_call_key` cases;
- XLSForm and CHT: `fn_ratio_1` read by both calls, `fn_ratio_2`, three `fn_` rows in all,
  `fn_ratio_1` before its reader; the branch call after `extra`; the forms convert with pyxform;
- DHIS2: one program rule variable per distinct call, read by the callers;
- FHIR: no hidden calculate, the body written in FHIRPath for each item reading it;
- DHIS2, OpenMRS, HTML: `E_FUNCTION_NOT_EXPORTABLE` names the function and the strategy.

`tests/test_calculate_functions.py` reads the expansion through the hidden calculate, and its
XLSForm expectations name the `fn_` rows. `tests/test_output_capabilities.py` checks the
`function_bodies` feature against `declares_feature` and that no `function_calls` flag is left.

### 4. Phases

1. Items 1–3 of §1 (this branch).
2. **CHT**: write each function once as a JavaScript function in the form's
   `cht:extension-lib` library (like the decision tables' `dmn-<project>.js`), call it as
   `cht:extension-lib('<lib>.js', '<function>', …)`; `XLSFormCHTStrategy` then declares
   `function_bodies` (`@tricc/capabilities-cht` minor bump). Needs a JavaScript writer for every
   operator a body can hold; a body it cannot write stays `E_FUNCTION_NOT_EXPORTABLE`.
3. **OpenMRS**: the same with OpenMRS form JavaScript functions; `OpenMRSStrategy` then declares
   `function_bodies`.

---

## Open questions

None.

## Decisions

- 2026-12-27: `function_calls` goes; the `FUNCTION_CALL` wrapper is always built, a writer without
  a case for it writes the expansion (in conversation, approved design item 1).
- 2026-12-27: `function_bodies` is the feature of an output that defines functions, read through
  `declares_feature`; FHIR declares it now (item 2).
- 2026-12-27: outputs without it write one hidden calculate per distinct call, `fn_<name>_<n>`,
  placed as `sub_calculate` places its calculates (item 3).
- 2026-12-27: a hidden calculate is shared only within one activity and group (the relevance
  rule of item 3), and typed as the call's result.
- 2026-12-27: CHT (`cht:extension-lib`) and OpenMRS (JavaScript functions) are later phases.
