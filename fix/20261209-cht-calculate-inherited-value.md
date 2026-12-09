<!-- fix: slug=cht-calculate-inherited-value -->

# CHT: a calculate's inherited value is written coalesce(., …) and latches at load

| Field             | Value                                                                  |
| ----------------- | ---------------------------------------------------------------------- |
| **Status**        | Implemented                                                            |
| **Approved**      | 2026-12-09, in conversation                                            |
| **Branch target** | `fix/cht-calculate-inherited-value` → `develop`                        |
| **Scope**         | `XLSFormCHTStrategy` (and `XLSFormCHTHFStrategy`), `serializers/xls_form` |
| **Related**       | `feature/20261204-version-inheritance-at-export.md`                    |

---

## Part I — Issue analysis

### Symptoms

The Global ALMANACH child form (drawios of global-almanach `main`, `XLSFormCHTHFStrategy`) proposes
"Severe pneumonia or very severe disease" and every SAM/MAM classification for every child,
from the moment the form loads. Against the CDSS test harness 12 of 281 cases pass, against
all of them for the release built on 2026-11-27.

The classification calculates read:

```
CHE_B23_DE03_Vv_2 = number((coalesce(., (<rule>)) or coalesce(., ${CHE_B23_DE03_Vv_1})>=1)
```

where the release wrote `number(${CHE_B23_DE03_Vv_1}>=1 or (<rule>))`.

### Who is affected

`XLSFormCHTStrategy` and `XLSFormCHTHFStrategy`: every expression holding a
`GET_INHERITED_VALUE` that is not a question's own pre-fill — a calculate defined more than
once (its own rule wrapped for inheritance) and any read of a concept captured more than once.
28 calculates in the Global child form, 11 of them classifications.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `coalesce(., …)` only in a question's own `calculation` (pre-filled from its earlier versions, keeps what is typed) | `coalesce(., …)` wherever `GET_INHERITED_VALUE` is written, so `.` is the calculate being computed |

In a calculate, `coalesce(., <boolean>)` returns the string `"false"` when `.` is empty; a
non-empty string is true, so `number(...)` gives 1 at load, and once `.` is 1 it never changes.

### How to reproduce

`tests/data/yaml/inheritance_calculate_rule.yaml` built with `-O XLSFormCHTStrategy`: the
second `severe` reads `coalesce(., coalesce(${weight_Vv_2}, …))<5`.

### Out of scope

- Which commit started wrapping a calculate's own rule in `GET_INHERITED_VALUE`
  (`get_version_inheritance`): the release-era tricc is not identified, and older commits
  cannot build the drawios (decision tables). The rule's wrapping is correct for FHIR, which
  writes it without `.`.
- D3 of the same run (mixed-type `if`), the z-score sex codes, the harness's contact summary.

---

## Part II — Fix approach

### 1. Root cause

`XLSFormCHTStrategy.tricc_operation_get_inherited_value` always prepended `"."`. It was
written for a question pre-filled from its earlier versions (`get_version_inheritance` sets
`node.expression = GET_INHERITED_VALUE(prev versions)` on an input), where `.` is the question.
The same operator is also produced for a calculate's own rule (`GET_INHERITED_VALUE([rule,
*siblings])`) and for a read of a multi-version concept inside another expression; there `.`
is the field being computed.

### 2. Fix

Rule: CHT writes `coalesce(., <versions>)` only while writing the `calculation` cell of a
question (`TriccNodeInputModel`); elsewhere `GET_INHERITED_VALUE` is `coalesce(<versions>)`, as
in `XLSFormStrategy`.

`XLSFormStrategy.value_owner(node)` marks the node whose `calculation` cell is being written;
`get_attr_if_exists` (serializer) sets it for that column; the CHT override prepends `.` only
when the owner is an input.

### 3. Code checklist

- [x] `XLSFormStrategy._value_owner` and `value_owner()` context manager
- [x] `serializers/xls_form.get_attr_if_exists`: `calculation` written inside `value_owner(node)`
- [x] `XLSFormCHTStrategy.tricc_operation_get_inherited_value`: `.` only for an input owner

### 4. Tests

`tests/test_strategies/test_cht_inherited_value.py`: the operator with a question, a calculate
and no owner; and the built fixture (question pre-fill keeps `.`, the calculates have none).
They fail before the fix.

### 5. Acceptance criteria

- The fixture's `weight_Vv_2` is `coalesce(., …)`; no `severe*` calculation has `coalesce(., `.
- The Global child form has `coalesce(., ` only in questions.

---

## Open questions

None.
