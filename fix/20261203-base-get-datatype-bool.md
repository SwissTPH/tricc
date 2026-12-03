# Bug: `get_datatype` never reports `boolean`

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/116-118-120-121-122-bundle` → `refactor/code-quality` |
| **Scope**         | `models` (`tricc_oo/models/base.py`, `TriccValueMixin`) |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6` by `tests/test_value_datatype.py`. |
| **Issue**         | #121 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The data type of a literal value (`true`, `false`, a number, a text) is worked out from the
value. The test for a boolean compares the type's text with `"bool"`, which never matches, so a
`true` or `false` literal is never typed `boolean`. It is typed `<class 'bool'>`, a name no other
code knows.

Expressions built from such literals get the same wrong type: `if(cond, true, false)` is not
`boolean` either.

### Who is affected

Every step that picks a rule from an expression's data type, for expressions that are or end in
a `true`/`false` literal:

- calculate versions: a later version that is the literal `false` replaces the earlier versions
  (`coalesce(false, earlier)`) instead of being OR-ed with them, as boolean versions are;
- boolean simplification is skipped;
- XLSForm: a calculate with an applicability condition is wrapped in `if(...)` instead of
  `and(...)`;
- `required` given as an expression gets an extra `istrue(...)`.

Only the first case can change a result; the others give equivalent but longer expressions.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `true` / `false` literal → `boolean` | `<class 'bool'>` |
| `if(cond, true, false)` → `boolean` | `<class 'bool'>` |
| A literal `false` version of a calculate is OR-ed with the earlier versions | `coalesce(false, earlier)`: the earlier versions are ignored |

### How to reproduce

1. `TriccStatic(True).get_datatype()` → `"<class 'bool'>"`.
2. `merge_expressions(TriccStatic(False), TriccReference("prev_calc"))` → `coalesce(...)`.

### Out of scope

- Other literal types are also typed oddly (`1.5` → `<class 'float'>`, `-2` → `<class 'int'>`,
  `"a"` → `<class 'str'>`). See Open question 1.
- The other defects found by the same pass have their own issues.

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/models/base.py:390`, `TriccValueMixin.get_datatype` (shared by `TriccStatic` and
`TriccReference`; the issue named `TriccNodeBaseModel`, which has its own `get_datatype` at
line 101 and is not affected):

```python
if str(type(self.value)) == "bool":
```

`str(bool)` is `"<class 'bool'>"`, so the test is never true. `str(True).isnumeric()` is false,
so the method returns `str(type(self.value))`, i.e. `"<class 'bool'>"`.

`TriccOperation.get_datatype` (line 672) takes the type of its operands through
`get_reference_datatype` (line 736) for `IF`, `IFS`, `CASE`, `PARENTHESIS` and calls, so the wrong
type spreads to those expressions.

Readers that compare with `"boolean"`:

- `visitors/tricc.py:437` `merge_expressions`: `boolean` → `or_join`, else `coalesce`. This is
  the case that changes a result.
- `models/base.py:1549` and `:1562` (boolean simplification), `:1369`.
- `serializers/xls_form.py:504` (applicability wrapping), `converters/xml_to_tricc.py:1312`
  (`_as_boolean_required`).

### 2. Fix

Rule: a literal whose value is a Python `bool` has data type `boolean`. The test for `bool` comes
before the numeric test (`bool` is a subclass of `int`).

Change: `if isinstance(self.value, bool): return "boolean"` at line 391.

### 3. Code checklist

- [x] `models/base.py:391`: `isinstance(self.value, bool)`.
- [x] Docstring on `TriccValueMixin.get_datatype` listing what it returns.

### 4. Tests

- `tests/test_value_datatype.py` (patch `tricc-121.test.patch`):
  - `test_bool_literal_is_boolean[True|False]`: **seen failing** (`"<class 'bool'>"`).
  - `test_if_with_bool_branches_is_boolean`: **seen failing**.
  - `test_merge_of_false_literal_keeps_prior_versions`: **seen failing** (`coalesce`); after the
    fix the result is `istrue(prev_calc)` (`false OR istrue(prev)` simplified).
  - `test_numeric_literal_unchanged[1|"3"]`: guards the numeric branch; passes today.
- With the one-line change applied on a scratch copy, the full suite gave 2023 passed, 147
  skipped and only the merge test failing before its assertion was adjusted to the simplified
  form. No existing test or regression output changed.

### 5. Acceptance criteria

- All tests in `tests/test_value_datatype.py` pass; the full suite stays green.
- A calculate whose later version is the literal `false` keeps its earlier versions (OR rule).

---

## Open questions

None.

---

## Decisions

- 2026-12-03: Part I corrected: the method is `TriccValueMixin.get_datatype` (literals and references), not `TriccNodeBaseModel`; the visible effect (calculate version merge) added. (analysis)
- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: Open question 1 (normalise the other literal types too): recommendation accepted, no; this fix is `bool` only, the others need their own issue. (@delcroip)
- 2026-12-03: Open question 2 (a literal `false` version no longer overrides earlier versions): recommendation accepted; noted under `[Unreleased]` in `CHANGELOG.md`. (@delcroip)
- 2026-12-03: Root cause re-checked on `refactor/code-quality` (PR #128): unchanged (`models/base.py:391`). Six pre-existing flake8 hits in `models/base.py` (trailing whitespace, a mis-indented comment, an extra blank line) fixed; layout only. `docs/codebase-summary.md` §10 updated. (implementation)
