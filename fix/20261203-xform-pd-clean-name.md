# Bug: CHT pause helpers: `chf_clean_name(remove_dots=True)` crashes and task strings lose a separator

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/116-118-120-121-122-bundle` → `refactor/code-quality` |
| **Scope**         | `tricc_oo/visitors/xform_pd.py` (used by `XLSFormCHTStrategy`) |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6` with `tests/test_xform_pd.py`. |
| **Issue**         | #120 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

`chf_clean_name('a.b', remove_dots=True)` raises `TypeError: 'bool' object is not callable`. `get_tasksstrings` writes `getField(report, 'inputs.gafever')` instead of `'inputs.g.afever'` for a field `afever` inside groups `inputs` / `g`.

### Who is affected

Code that calls these two helpers of the public `tricc_oo` package (custom CHT task scripts). Inside `tricc_oo` neither is called today: the CHT build uses only `make_breakpoints` and `get_task_js` from this module, so CHT outputs are not affected. Part I first said "CHT builds that use pause forms"; that is corrected here.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `chf_clean_name(..., remove_dots=True)` returns the name with `_` for `.`; task paths join every group and the name with `.`. | `TypeError`; the last group and the name run together. |

### How to reproduce

1. `chf_clean_name('a.b', remove_dots=True)`.
2. `get_tasksstrings(['afever'], survey)` with `afever` inside `begin group inputs` / `begin group g`.

### Out of scope

- Whether `getField` reads the `["a.b"]` bracket form of a dotted name (unchanged).
- The other defects found by the same pass have their own issues.

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/visitors/xform_pd.py`:

- `chf_clean_name(s, remove_dots=False)` (`:18-26`): the parameter shadows the module function `remove_dots` (`:14`), so with `remove_dots=True` the body calls `True(s)`.
- `get_tasksstrings` (`:142-167`, line `:163`): `".".join(fullpath) + chf_clean_name(s)` joins the groups with `.` but appends the name with no separator.
- Same shadowing pattern, the other way round, in `make_breakpoints` (`:98`): `if remove_dots:` tests the module function (always true) instead of the `replace_dots` parameter. The only caller passes `replace_dots=True` (`xlsform_cht.py:808`), so there is no visible effect today; and its replacement dict (`"$a.b"` → `"$a_b"`, `regex=False`) only matches cells equal to that exact text, so it never rewrites a `${a.b}` reference (Open question 2).

`chf_clean_name` and `get_tasksstrings` have no caller in `tricc_oo` (`grep -rn xform_pd`: only `make_breakpoints`, `get_task_js` are imported).

### 2. Fix

Rules:

- No parameter in `xform_pd.py` has the name of a module function.
- A task path is the open groups and the field name joined with `.`; a dotted field name keeps its bracket form `group["a.b"]`.
- `make_breakpoints` rewrites references only when `replace_dots` is true.

Change:

- Rename the module function `remove_dots` to `_dots_to_underscores` (update `:85`, `:100`); keep the `chf_clean_name(s, remove_dots=False)` keyword (public signature).
- `get_tasksstrings`: `path = ".".join(fullpath)`; dot-free name → `f"{path}.{s}"`, dotted name → `f'{path}["{s}"]'`; no group → `chf_clean_name(s)` as today.
- `make_breakpoints:98`: `if replace_dots:`.

### 3. Code checklist

- [x] Rename the module helper; `chf_clean_name` calls it.
- [x] `get_tasksstrings` separator.
- [x] `make_breakpoints` condition on `replace_dots`.
- [x] Docstring on `chf_clean_name` (the three cases).

### 4. Tests

`tests/test_xform_pd.py` (added to the tests PR #128 created; names as there):

- `TestTaskStrings::test_remove_dots_replaces_them_with_underscores`: `'p.age'` → `'p_age'`. Fails today with the `TypeError`.
- `TestTaskStrings::test_a_dotted_name_uses_the_bracket_form` (existing): `'p.age'` → `'["p.age"]'`, `'fever'` → `'fever'` (guard; passes).
- `TestTaskStrings::test_a_field_in_a_group_keeps_the_separator`: `inputs.g_a.fever`. Fails today (`inputs.g_afever`). `test_a_dotted_field_in_a_group_uses_the_bracket_form` guards `inputs.g_a["p.age"]`.
- `TestTaskStrings::test_a_closed_group_is_not_in_the_path`: a closed group is not in the path (guard; passes).

- `TestMakeBreakpoints::test_replace_dots_false_keeps_the_values`: with `replace_dots=False` a kept calculation stays `1`, not `'1'`. Fails today: the `if remove_dots:` branch always runs `astype(str)`. (#128 added the `replace_dots=True` tests.)

### 5. Acceptance criteria

- The regression tests pass; the full suite and `flake8 tricc_oo` stay green.
- CHT builds with `replace_dots=True` (the only caller) are unchanged.

---

## Open questions

None.

---

## Decisions

- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: Open question 1 (delete `chf_clean_name` / `get_tasksstrings` instead): recommendation accepted, repair them; revisit in a clean-up pass. (@delcroip)
- 2026-12-03: Open question 2 (`make_breakpoints` never rewrites `${a.b}` references): recommendation accepted, left out of this fix; file it only if a dotted name reaches a pause form. (@delcroip)
- 2026-12-03: Root cause re-checked on `refactor/code-quality` (PR #128): unchanged. #128 added `tests/test_xform_pd.py` (defaults, bare path, `make_breakpoints` with `replace_dots=True`); the regression tests are added to its classes instead of a new file, plus a guard for a dotted name inside a group (`inputs.g_a["p.age"]`). The module function `remove_dots` had no importer, so its rename to `_dots_to_underscores` breaks no caller. `docs/codebase-summary.md` §10 updated. (implementation)
