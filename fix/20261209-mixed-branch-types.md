# An if / case whose branches have different types is typed from its first branch, unchecked

| Field             | Value                                                                        |
| ----------------- | ---------------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-09, in conversation)                           |
| **Branch target** | `fix/177-mixed-branch-types` → `develop`                                     |
| **Scope**         | `models` (`TriccOperation.get_datatype`, `TriccValueMixin.get_datatype`), import (`DrawioStrategy`, `YamlStrategy` through `BaseInputStrategy.link_project`), `visitors` (`expression_checks`) |
| **Related**       | #121 (`fix/20261203-base-get-datatype-bool.md`), #176                        |
| **Issue**         | #177                                                                         |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

In the Global ALMANACH child form, a measured temperature never counted as fever. The drawing has

```
CHE.B6.DE04 = if ("CHE.B6.DE04R" = 0 and "CHE.B6.DE04A" = 0) then false
              else if (... = 'Low body temperature') then 'Low body temperature'
              ... else 'Very high body temperature'
```

The first branch is `false` and the others are strings. TRICC typed the whole `if` as `boolean`
from its first branch, so the CHT export joined the page gate with `and` and cast the result with
`number()`:

```
number((if(..., 0, if(..., 'Low body temperature', ...))) and not(selected(${CHE_B7_B8_B9_DE01}, 'CHE.B7.B8.B9.DE03')))
```

At 38.6 °C the category was "Very high body temperature", but `CHE_B6_DE04` was `"1"`, and every
`CHE_B6_DE04 = 'High body temperature'` test was false. Before #121 a `false` literal was not
typed `boolean`, so the same drawing gave `if(<gate>, <category>, 0)`, which worked. The import
said nothing about the mixed types. The author fix was `then null` (global-almanach #135); the
tool should have reported the drawing.

### Who is affected

Any expression whose type is taken from its operands: the XLSForm family (calculate gating,
`number()` casts), FHIR and CQL typing, and boolean simplification. Drawio and YAML projects alike.

### Expected vs actual

Reproduced on `develop` `48776cb` with `transform_cql_to_operation(...).get_datatype()`:

| Expression | Expected | Actual |
| ---------- | -------- | ------ |
| `if "a" = 0 then false else 'Low'` | mixed types, reported at import | `boolean` (first branch) |
| `if "a" = 0 then 'Low' else false` | mixed types, reported at import (same as above) | `<class 'str'>`: the type depends on branch order |
| `if "a" = 0 then 1 else 'Low'` | mixed types, reported at import | `number` |
| `case when "a" = 0 then false when "a" = 1 then 'Low' else 'High' end` | reported at import | `mixed`, but nothing is reported |
| `if "a" = 0 then null else 'Low'` | `string`: `null` has no type and does not count | `None`: the `null` branch makes the whole `if` untyped |
| `if "a" = 0 then DrugDosage('x', "w") else 'Low'` | the declared type of the table's output, or untyped (counted like `null`) when the definition declares none | `<class 'str'>` |
| `DrugDosage('x', "w")` alone | the declared output type, or no type | `<class 'str'>`: the type of its first argument, the table id `'x'` |

### How to reproduce

```python
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation as t
t("if \"a\" = 0 then false else 'Low'").get_datatype()  # 'boolean'
t("if \"a\" = 0 then 'Low' else false").get_datatype()  # "<class 'str'>"
t("if \"a\" = 0 then null else 'Low'").get_datatype()   # None
t("DrugDosage('x', \"w\")").get_datatype()              # "<class 'str'>"
```

### Requested behaviour (from the discussion)

- **Check at import:** an `if` / `case` / `ifs` whose result branches have different types is
  reported on the node, the way other authoring errors are. It is not silently typed.
- **`null` does not count:** a `null` branch is ignored when the type is worked out, so
  `if … then null else 'Low'` is a string.
- **External functions:** a call whose definition or signature declares no return type (a
  decision table without a typed output, an extension or native function, a calculate function
  with no declared type) counts like `null`: untyped, so it neither sets nor conflicts with the
  type. A declared return type is used. A call is never typed from its first argument.

### Out of scope

- The author fix in the Global drawings (done in global-almanach #135).
- `XLSFormCHTStrategy` writing `coalesce(., …)` in calculates (#176).

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/models/base.py`:

- `TriccOperation.get_datatype` types `IF` with `get_reference_datatype(self.reference[1:])`.
  `get_reference_datatype` returns inside its loop, so it only ever reads the first operand it is
  given: the `then` branch. `if c then false else 'Low'` is `boolean`, and swapping the branches
  changes the type.
- `IFS` / `CASE` collect every branch and return `"mixed"`, but they add `None` (the type of
  `null`) as a type of its own, so `case … then null … else 'x'` is `mixed` too. Nothing reads
  `"mixed"` as an error: the import never reports it.
- Calls are typed from their first operand. An unexpanded table call parses as `DMN` with the
  function name first (`DrugDosage`, a text literal), a project function or an alias as `NATIVE`
  with the name as a raw `str`, so the call is "typed" `<class 'str'>`.
- `TriccValueMixin.get_datatype` returns `str(type(value))` for every literal that is not a
  `bool` or an all-digit value: `'Low'` is `<class 'str'>`, `1.5` is `<class 'float'>`, `-2` is
  `<class 'int'>`. A `TriccReference` (a name, before it is bound to a node) is `<class 'str'>`
  too, as if it were a text. No reader compares with those spellings (checked: `grep "<class"`
  over `tricc_oo/`), so they act as "unknown" everywhere, except that a text and a reference
  cannot be told apart.

The import has no check on the result types of a branching expression at all.

### 2. Fix

**Value types.** The data type of an expression is one of `boolean`, `number`, `string`, `date`,
`list`, `mixed` or none (untyped).

- Literal (`TriccValueMixin.get_datatype` on `TriccStatic`): `bool` → `boolean`; `int` / `float`
  (a `TriccQuantity` too) → `number`; `str` → `number` when all digits (unchanged, #121),
  else `string`; anything else (a node used as a value) → none.
- `TriccReference` → none: a name has no type of its own until it is bound to its node.
- `TriccNull` → none (unchanged).

**Branch rule** (`IF`, `IFS`, `CASE`). The type of a branching expression is worked out from its
result branches only (not the conditions, not the value a value-`CASE` tests):

1. Each branch is typed. A branch that is `null`, a call with no declared type, or itself
   `mixed`, has no type and is ignored (rule 2 and 3 of the discussion; an inner `mixed`
   expression is reported on its own, not again on the outer one).
2. A branch that is a node or a reference ("weak" type: a calculate node reports `boolean` by
   default whatever it computes) is ignored too, unless no branch has a value type: then the
   first weak type is kept, as before the fix.
3. The value types left (`integer`/`decimal`/`quantity` read as `number`, `text` as `string`,
   `dateTime` as `date`): none → untyped; one → that type; more than one → `mixed`. A text
   literal made of digits (`'3'`, typed `number` by #121) next to text branches counts as
   `string`.

**Calls.** A call is never typed from its first operand.

- `DMN` (`DMN`, `DMNFirst`, `DrugDosage`…) and `NATIVE` (a function called as written) have no
  type in the model, which has no access to the project; the import check types them from the
  project: the table output column's `type:` (`DMNList` → `list`), a built-in table's typed
  outputs (z-score LMS: `decimal`), a project CQL function's `returns`, a calculate function's
  dictionary `dataType`, `BUILTIN_FUNCTION_TYPES` (`zscore` → `decimal`). A table output written
  without `type:` and a dictionary function without `dataType` are untyped (`TableColumn.typed`,
  `FunctionSignature.typed`, both `False` then); so is a function nobody declares.
- `DMN_CALL` / `FUNCTION_CALL` (kept calls after the expansion) keep their type from operand 0,
  which is the expanded body (not an argument).

**Import check.** `check_branch_types(project)` (`tricc_oo/visitors/expression_checks.py`) walks
every expression of every node (pages and library calculates) before the walk, from
`BaseInputStrategy.link_project`, the place both `DrawioStrategy` and `YamlStrategy` go through.
Every `IF` / `IFS` / `CASE` whose branch rule gives `mixed` is a finding; each is logged, and the
check raises `ExpressionTypeError` with code `E_CQL_MIXED_BRANCH_TYPES`, naming the node, its
activity and the branch types:

```
E_CQL_MIXED_BRANCH_TYPES: 'CHE.B6.DE04' (Measurements): an if has branches of different types (boolean, string); make the branches the same type, or use null for "no value"
```

### 3. Code checklist

- [x] `models/base.py`: `TriccValueMixin.get_datatype` normalised (`number`, `string`, none);
      `TriccReference.get_datatype` → `None`.
- [x] `models/base.py`: `value_type()` (canonical names), `branch_values()` (the result branches
      of `IF` / `IFS` / `CASE`), `branch_datatype()` (the branch rule, with an optional
      `call_type` resolver), `TriccOperation.get_datatype(call_type=None)`; `DMN` / `NATIVE`
      typed by the resolver only; `get_reference_datatype` reads the first operand without the
      `<class …>` fallbacks.
- [x] `models/decision_table.py`: `TableColumn.typed` (`False` when the YAML has no `type:`).
- [x] `converters/cql_library.py`: `FunctionSignature.typed` (`False` for a dictionary function
      without `dataType`).
- [x] `visitors/expression_checks.py`: `call_datatype()`, `check_branch_types()`,
      `ExpressionTypeError`, `E_CQL_MIXED_BRANCH_TYPES`.
- [x] `strategies/input/base_input_strategy.py`: `link_project` runs `check_branch_types` first.
- [x] `serializers/xls_form.py` (§6): `may_be_empty()`, `EMPTY_RESULT_CALLS`,
      `gated_calculation()` (shared by `get_attr_if_exists`); `get_xfrom_trad` does not cast a
      `number` calculate that may be empty.

### 4. Tests

`tests/test_mixed_branch_types.py`:

- the issue's table, one case per row (`get_datatype`), both branch orders; `null` ignored; a
  call alone and in a branch is untyped in the model;
- literal spellings: `'Low'` → `string`, `1.5` / `-2` → `number`, a reference → none;
- `check_branch_types` on a project: each mixed row reported with node, activity and types;
  `null`, an untyped table output, an undeclared function, a node branch are not; a typed table
  output (`string` vs a number branch), `DMNList`, a typed calculate function and a z-score
  conflict are; a typed table output that matches is not;
- the YAML fixture `tests/data/yaml/mixed_branch_types.yaml` (`then false else 'Low'`) fails to
  load with `E_CQL_MIXED_BRANCH_TYPES`; the same with `then null` loads and the XLSForm
  calculate is not cast with `number()`.

Before the fix, 19 of the 25 model cases failed for the reasons in §1 (first branch, `null`
counted, `<class …>` spellings, calls typed from operand 0); the import tests could not run (no
check). After: 45 passed.

`tests/test_decision_tables.py`: `test_quantity_project_converts_in_the_form` and
`test_instance_lookup_tests_empty_on_the_question` now expect `number(…)` around the dose: a
`quantity` output with decimal cells (`2.5`) was `<class 'float'>`, it is `number`, so the
XLSForm calculate is cast like one with integer cells. Full suite: 2461 passed, 150 skipped.

### Measured on the Global ALMANACH projects (`-O XLSFormCHTHFStrategy`)

Findings (the same three in each project; the native build reports them once per intervention):

| Node | Expression | Types |
| ---- | ---------- | ----- |
| `CHE.B6.DE04` | `if … then false else <category texts>` (child drawio, native `global.tricc`; not in the `then null` drawio) | boolean, string |
| `CHE.B6.DE04R` | `case … then '<category>' … else 0 end` | number, string |
| `CHE.B6.DE04A` | `case … then '<category>' … else 0 end` | number, string |

So the `then null` drawio project no longer builds either: `CHE.B6.DE04R` / `DE04A` return `0`
as "no category" next to texts (and `CHE.B6.DE04` tests `= 0`). See Open question 3.

With the check made log-only (scratch runner), the XLSForm survey differs from `develop` only in:
`CHE_B6_DE04` (`then null`: `false()` → `''` for the null branch, form
`if(not(selected(…)), <category>, 0)` kept, no `number()`; `then false`: no longer
`number((… ) and not(selected(…)))` but `if(not(selected(…)), <category>, 0)`), `sex_who`
(`false()` → `''`, a text calculate), and `number(…)` added around decimal calculates
(`ds_zinc` `if(… , 0.5, 1)`) and quantity table calls (`diazepam_dose`, `ds_artesunate_syr`,
`ds_gentamicin_syr_yi`, `ds_ceftriaxone_yi`). Facility form unchanged.

### 5. Acceptance criteria

- Every test above passes; the full suite stays green.
- The Global child drawio project with `then false` in `CHE.B6.DE04` is reported at import. The
  `then null` version gives `CHE_B6_DE04` as `if(not(selected(…)), <category>, 0)` without
  `number()`, but its build stops on `CHE.B6.DE04R` / `DE04A` (`else 0`, Open question 3).

### 6. XLSForm `number()` cast of a value that can be empty (#178 amendment)

Decided 2026-12-09 (in conversation). In the XLSForm family (`XLSFormStrategy` and its CDSS / CHT /
CHT HF subclasses, which do not override it), a calculate typed `number` or `boolean` is written
`number(<expression>)` by `serializers/xls_form.get_xfrom_trad`. With §2, decimal and quantity
calculates became `number`, so table calls (`ds_zinc`, `diazepam_dose`, `ds_artesunate_syr`,
`ds_gentamicin_syr_yi`, `ds_ceftriaxone_yi` in the Global build) got the cast; integer outputs
already had it. `number('')` is NaN, while `''` stays empty, and a call gives `''` when no row
matches or an argument is empty.

**Rule.** A calculate typed `number` is **not** cast when its value can be empty
(`may_be_empty`), worked out on the expression as written, after the applicability gating of a
calculate without previous node (`gated_calculation`, shared with `get_attr_if_exists`):

- `null` and the literal `''` (the `else` of the gating when the applicability is not boolean);
- any call: `DMN`, `DMN_CALL` (inline, `instance('dmn_…')` lookup, or CHT
  `cht:extension-lib(…)`), `FUNCTION_CALL`, `NATIVE` (`EMPTY_RESULT_CALLS`), whatever its
  declared type;
- an `if` / `ifs` / `case` with such a branch (recursively, through parentheses), or without
  `else` (written `''`).

Anything else typed `number` is still cast (`if(…, 0.5, 1)`, `"temp" + 1`). A calculate typed
`boolean` is always cast: `number()` of a boolean is `0` or `1`, never NaN, and the stored `1` /
`0` is what other expressions test. The group calculates written by `start_group` (boolean
gates) are unchanged.

Tests: `tests/test_number_cast_empty.py` (`may_be_empty` cases; the YAML fixture
`tests/data/yaml/number_cast_empty.yaml` built with `XLSFormStrategy`; the
`calculate_functions` and `decision_table_quantities` projects with `XLSFormStrategy` and
`XLSFormCHTStrategy`). Before the change, the 6 build cases failed (`number(` present). The
expectations of §4 in `tests/test_decision_tables.py` go back to no `number()` around the dose,
and `tests/test_calculate_functions.py` expects `bmi` / `bmi_record` without it.

---

## Open questions

1. DrawTRICC (tricc-frontend) does not run this check; it reports the same expression only when
   the build runs. Recommendation: mirror the branch rule in the frontend validation (its own
   spec, `tricc-frontend/fix/`), with the same code.
2. `encode_table` writes `type: string` for an output column read without `type:`, so saving an
   untyped table from TRICC types it. Recommendation: leave it (the editor always writes `type:`).
3. `CHE.B6.DE04R` / `CHE.B6.DE04A` (`else 0` after text categories) are errors under rule 1, so
   the Global child form (drawio `then null` version and native) does not build until they read
   `else null` and `CHE.B6.DE04` tests `is null` instead of `= 0`. Recommendation: fix the
   drawings (global-almanach), keep the error; downgrading number-vs-text to a warning is the
   alternative if a release cannot wait.
4. ~~A decimal or quantity calculate is now cast with `number()`~~: settled, §6 (no cast when
   the value can be empty).

---

## Decisions

- 2026-12-09: approved in conversation; rules 1–3 (error at import, `null` ignored, untyped
  calls count like `null`) and the literal normalisation decided by @delcroip.
- 2026-12-09: no `number()` around a numeric calculate that can be empty (calls, nullable
  `if` / `case`), integer outputs included; booleans keep it (§6, Open question 4). (@delcroip)
- 2026-12-09: implemented; the error is kept for the `else 0` findings in the Global child form
  (Open question 3), not downgraded. (implementation)
