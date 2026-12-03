# Simplify expressions before export (replace `simplify_with_sympy`)

| Field | Value |
|-------|-------|
| **Status** | Implemented (approved 2026-12-02, in conversation) |
| **Branch target** | `develop` (branch `fix/simplify-operations`) |
| **Scope** | every output strategy (works on `TriccOperation` trees) |
| **Related** | PR #128 (removes `simplify_with_sympy` as unused; this fix replaces it instead), `feature/20261123-decision-tables.md` (inline vs kept `DMN_CALL`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Relevance and calculations are built by joining the conditions of every path that reaches a
node. The result is often redundant: a rhombus answered "yes" and "no" that leads to the same
place gives `(c and X) or (not c and X)`; two paths with a common start give
`(A and B) or (A and C)`; `x > 3 and x > 5`; `x + 1 + 1`. The form evaluates all of it at
runtime.

`simplify_with_sympy` (`tricc_oo/models/base.py`) was meant to fix this but never ran:
its only call (XLSForm) is commented out. Run by hand, it changes almost nothing:

| Cause | Effect |
|---|---|
| It returns early when the expression contains `istrue(...)` | TRICC relevance is mostly `istrue(...)`: nothing is simplified |
| It keeps a result only when it differs from the SymPy expression it built | SymPy already folds `x+1+1`, `x-x`, `not(not a)` while building, so the simplified form "equals" the built one and is thrown away |
| The way back to TRICC is wrong | `1/x` came back as `x / 1`; `sp.round` does not exist; a subtraction became `multiplied(-1, y)` |
| `isfalse(x)` was read as `not istrue(x)` | wrong when `x` is empty (both are false) |
| SymPy's two-valued logic | `a or not a` becomes `true`, but in FHIRPath / CQL a null `a` gives null |

### Expected vs actual (measured on the exported forms, `simplify_expressions` off → on)

| Form | XLSForm (CHT) relevance + calculation | FHIR JSON + CQL |
|---|---|---|
| `tests/data/etat.drawio` | 3568 → 2909 characters (-18 %) | 142 093 → 141 343 bytes |
| `tests/data/demo.drawio`, `combacal.drawio` | unchanged | unchanged |

ODK Validate accepts every form; the conversion adds about 0.5 s on `etat`. Example
(`etat_a_009`, both answers of the age rhombus lead to the choking question):

| | Relevance |
|---|---|
| Off | `(coalesce(${etat_r_001},'')='etat.r.001.1' and coalesce(${etat_a_008},'')=1) or (coalesce(${etat_a_008},'')=1 and not(coalesce(${etat_r_001},'')='etat.r.001.1'))` |
| On (XLSForm) | `coalesce(${etat_a_008},'')=1` |
| On (FHIR) | factored: the choking test once, `(age = 1 or not age = 1)` kept |

In FHIR the age test stays: an unanswered age question is null and the original relevance is
null too. XLSForm has no null (an empty answer makes the test false), so the second,
two-valued pass at serialization removes it.

### Out of scope

- Reasoning across the branches of an `ifs` (a later branch can assume the earlier ones are
  false: `w >= 15 and w < 20` after `w >= 20`). This is what would shorten an inline DMN
  expansion; it is a follow-up.
- Solving comparisons (`x + 2 > 5` → `x > 3`).

---

## Part II — Fix

### Semantics

New module `tricc_oo/models/simplify.py`, `simplify_operation(expr, null_values=True)`:

- **Variables.** A reference, a node, `istrue/isfalse/exists/isnull(x)`, a comparison, and
  every operator without algebra (functions, `if`, `ifs`, `coalesce`, …) is a variable. The
  arguments of such an operator are simplified on their own.
- **Calls.** A kept call (`DMN_CALL`, `FUNCTION_CALL`) is a variable and is not looked into. A table or function
  expanded at the call site is ordinary operators and is simplified like the rest.
- **Boolean.** Flattening, constants, duplicates, absorption, minimisation (Quine-McCluskey via
  SymPy `simplify_logic`, up to 8 variables), then factorisation of the most shared term
  (`a&b | a&c` → `a & (b|c)`). `isnottrue(x)` = `not istrue(x)` and the like are written back
  as the single operator.
- **Bounds.** `x > 3 and x > 5` → `x > 5`; `x > 3 or x > 5` → `x > 3` (also sound with null).
- **Arithmetic.** `+ - * /`: constants folded, like terms collected (`x+1+1` → `x+2`,
  `2x+3x` → `5x`, `x/2/2` → `x/4`). A result that no longer uses a variable is rejected:
  `x - x` stays (null / NaN when `x` is empty), so does `(x+y) - y`.
- **Null: one logic, FHIRPath / CQL, for every output.** Comparisons and references can be
  null, `istrue`-style tests cannot; a boolean result is kept only if it equals the original for
  every true / false / null combination (Kleene truth table, at most 20 000 rows).
- **Null literal.** `TriccNull` (`tricc_oo/models/base.py`), what CQL `null` now parses to
  (before: a bare `None` inside the operation). It is a constant, not a variable:
  `null or not null` is null. A comparison or arithmetic on it is null; `istrue(null)`,
  `isfalse(null)`, `exists(null)` are false, `isnull(null)` is true; `not null` is null; `and`
  / `or` follow Kleene (`null and false` = false, `null or true` = true). A separate class, not
  `TriccStatic(None)`, so a literal built without its value is never taken for null.
- **Tests on a literal.** `isnull` / `isnotnull` / `exists` / `notexists` fold on any literal
  (`5 is null` → false), `istrue` / `isfalse` / `isnottrue` / `isnotfalse` on a boolean
  (`false is true` → false). They never give null: `null is false` is false, in CQL too. Not
  folded: the empty text `''` (a value in CQL, "not answered" in XLSForm). Example: a function
  `IsAdult(age) := age is not null and age >= 18` inlined for `IsAdult(25)` becomes `true`.
- **Writing null.** Each output at the final serialization: CQL `null`, FHIRPath `{}`, HTML /
  OpenMRS / CHT `context.expression` (JavaScript) `null`, DHIS2 `false` (no null literal in
  program rule expressions).
  XLSForm (XPath has no null): `''` as an argument of `coalesce` or of an operation that returns
  a text or a list (`concat`, …), else `false()`, including a whole relevance (an empty cell
  would mean "always relevant").
- **Outputs without null.** XLSForm and DHIS2 (`null_values = False` on the strategy) run a
  second pass when they serialize an expression, `simplify_operation(expr, null_values=False)`:
  every test is true or false and `null` in a test is false, as they write it. There
  `(c and X) or (not c and X)` → `X`, and `not(isnotnull(x) and y)` → `isnull(x) or not y`.
  A `coalesce` argument is a value, not a test: it stays null and is written `''`.
- **No expression is not null.** A missing relevance (`None`, no operation) stays "no
  condition": an empty cell in XLSForm, `true` in FHIR (unchanged).
- **Choice.** The result is used only when it is smaller (operators + leaves). Otherwise the
  same object comes back. Results are cached by structural key (`clear_simplify_cache()` at the
  start of a conversion).

### Wiring

1. `TriccOperation.simplify()` delegates to the module.
2. Project switch: `simplify_expressions: false` in `tricc.yaml` (default `true`) writes the
   expressions as built (`TriccProjectConfig` → `TriccIntervention.simplify_expressions`).
3. The model keeps one logic. `BaseOutPutStrategy.null_values` (True) says whether the output
   language has null; `XLSFormStrategy` (and CDSS, CHT, CHT HF) and `DHIS2Strategy` set it to
   False. Their `get_tricc_operation_expression` goes through
   `serialize_simplified()`: `simplify_for_output()` once on the whole expression (not again on
   its sub-expressions), honouring `simplify_expressions`; a result folded to a literal is
   returned as text like any expression.
4. `visitors/tricc.py` keeps `SIMPLIFY_EXPRESSIONS`, set by `set_expression_simplification()`
   from the project: by the draw.io input before its walk (relevance and calculations are first
   built while loading) and by `stashed_node_func` for the output walks (the callback is a
   method of the strategy, which holds the project).
5. Where: `simplify_expression()` on the result of `get_node_expressions`, and on every
   expression `process_reference` rewrites (references replaced at export), so what is
   compared and written is the simplified form.
6. A calculate read as a predecessor (`tricc.py`, `is_prev` and `TriccNodeDisplayCalculateBase`)
   is `istrue(node)` unless its full expression, once simplified, is a boolean that is no
   bigger (or a constant). **TBC at export**: the reader then no longer references the
   calculate; a FHIR populate of that calculate may need updating. The full expression is now
   built without `negate`; before, a constant one was negated twice (once when built, once by
   the final negation).
7. Removed: `simplify_with_sympy`, `apply_boolean_simplifications`,
   `collect_istrue_references`, `restore_istrue_wrappers`, `contains_istrue_operation` and the
   commented call in `xls_form.py`. `sympy` stays in `pyproject.toml`; PR #128 must drop its
   removal of the dependency (`6f9b3d2`) and of these functions.
8. `clear_simplify_cache()` runs with `clear_expression_walk_caches()` at each walk.
9. `TriccNull` is accepted wherever an expression is tested with
   `isinstance(x, (TriccOperation, TriccReference, TriccStatic))` (24 places), so a null
   relevance is written (`false()` in XLSForm) instead of being dropped as "no condition".
   The CQL constant evaluator, the call binding (`call_binding.bind_arguments`: decision tables
   and calculate functions) and `Retrieve(concept, null)` read it as null.

### Tests

`tests/test_simplify_operation.py`: absorption, factorisation (nested), two-valued `istrue`,
null-safe excluded middle, bounds, constant comparisons, arithmetic, dropped variables,
identity when nothing is gained, arguments of an opaque operator, kept `DMN_CALL` untouched,
inline DMN expansion still gives the shared table vectors; CQL `null` → `TriccNull`, null in
boolean logic, null through values and tests, how XLSForm / CQL / FHIRPath write it; the
project switch, the two-valued pass and which outputs declare null, and an `etat` build with
the switch on and off. `tests/test_skip_display_not_path.py`: the skip of an earlier version
may now be written in the De Morgan form (`${v} = '' or …`).
`tests/test_decision_tables.py`, `tests/test_calculate_functions.py`,
`tests/test_lang_catalogue.py`: `null` parses to `TriccNull` (the shared vector's kind `null`
is unchanged). `demo` / `etat` /
`combacal` rebuilt for XLSForm (CHT) and FHIR, on and off: all convert, ODK Validate passes.

### Decisions (2026-12-02)

1. One logic in the model, the FHIRPath / CQL one; null is saved as `TriccNull` and each output
   writes it at the final serialization (XLSForm `false()` or `''`, DHIS2 `false`, FHIR null).
   Outputs without null simplify again at serialization with the two-valued logic: it is a
   serialization matter.
2. The full expression of a calculate replaces `istrue(node)` whenever it is no bigger.
3. The simplification can be switched off per project (`simplify_expressions`).

### Noticed, not changed

`DHIS2Strategy` is not registered as an output strategy (`tests/build.py -O DHIS2Strategy`
fails on `develop` too), so its two-valued pass is only unit-tested.


`process_reference` writes the rewritten `default` into `node.relevance` instead of
`node.default` (`tricc_oo/visitors/tricc.py`, `default` branch).
