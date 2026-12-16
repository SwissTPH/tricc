# A conditional select option only works in the first instance of a repeated activity

| Field             | Value                                                                 |
| ----------------- | --------------------------------------------------------------------- |
| **Status**        | Approved (2026-12-16, in conversation)                                |
| **Branch target** | `fix/188-select-option-filter-instances` → `develop`                  |
| **Scope**         | `XLSFormStrategy` (and children: CDSS, CHT, CHT HF), `serializers/xls_form` |
| **Related**       | `fix/20260813-option-relevance-toggle.md` (FHIR side of option conditions) |
| **Issue**         | #188                                                                  |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

An activity is called several times (instance 1, 2, … 10). It holds a select_one question
where one option has a condition. In the XLSForm, every instance of the question gets its
own question row, but they all share one choice list. Each question row filters the list on
its own condition fingerprint, while the choice list only carries the fingerprint of the
first instance. In instances 2 and later the conditional option never shows, even when its
condition is true.

Reported by Marco Pereira.

### Who is affected

XLSForm exports (`XLSFormStrategy`, `XLSFormCDSSStrategy`, `XLSFormCHTStrategy`,
`XLSFormCHTHFStrategy`) of any activity called more than once that contains a select_one or
select_multiple with a conditional option.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| In each instance, the conditional option shows when that instance's condition is true. | Only the first instance can show it; in the other instances it is always hidden. |

### How to reproduce

Fixture `tests/data/yaml/select_option_filter_instances.yaml`: `module_c` asks `mc_val`
(integer) then `mc_level` (select_one `low` / `high`, with `high` only when `"mc_val" > 5`);
the main page calls `module_c` as instance 1 and instance 2.

```
python tests/build.py -i tests/data/yaml/select_option_filter_instances.yaml -o out/ -I YamlStrategy -O XLSFormStrategy
```

survey:

| type                | name          | choice_filter |
| ------------------- | ------------- | ------------- |
| select_one mc_level | mc_level_Vv_1 | `string-length(choice_filter)=0 or (choice_filter='6020e9e0249a' and coalesce(${mc_val_Vv_1},-2147483648)>5)` |
| select_one mc_level | mc_level_Vv_2 | `string-length(choice_filter)=0 or (choice_filter='8d0cdb5719bc' and coalesce(${mc_val_Vv_2},-2147483648)>5)` |

choices:

| list_name | value | choice_filter  |
| --------- | ----- | -------------- |
| mc_level  | low   |                |
| mc_level  | high  | `6020e9e0249a` |

`8d0cdb5719bc` is on no choice row, so `high` is never offered in instance 2.

### Out of scope

- FHIR / OpenSRP exports (option conditions are emitted per item there; not checked here).

---

## Part II — Fix approach

### 1. Root cause

`generate_choice_filter` (`tricc_oo/serializers/xls_form.py`) fingerprints an option's
condition with `gen_operation_hash(option.relevance)`, a hash of `str(relevance)`. By the
output stage the relevance of each instance's option is bound to that instance's nodes
(`more(integer:…|mc_val|1|1|…, 5)` vs `more(integer:…|mc_val|2|2|…, 5)`), so each instance
gets a different fingerprint. The question row of each instance filters on its own one, but
`generate_xls_form_export` writes a choice row only for the first `(list_name, value)` it
meets, so only instance 1's fingerprint is on a choice row.

The structure of the condition does not depend on the instance: only the nodes its references
are bound to do, and the nodes of every instance keep the same `name` (`mc_val`).

### 2. Fix

Rule: the fingerprint of a select option's condition is a blake2b hash (6 bytes, hex) of
`repr(expression_structural_key(relevance, name_only=True))`, the name-only key behind
`TriccOperation.origin_signature`: node references count by node name, not by node, so the same
authored condition gives the same fingerprint in every instance and in every build (`hash()` /
`origin_signature` itself is salted per process, so it is not used as the value). The choice
row (`generate_choice_filter` on a `TriccNodeSelectOption`) and the question's `choice_filter`
(on a `TriccNodeSelectOne` / `TriccNodeSelectMultiple`) both use this one function,
`option_filter_fingerprint`. Each question row pairs the fingerprint with its own instance's
bound condition, as before.

So all instances of a question share one fingerprint, which the single shared choice row
carries. Several options with the same condition share a fingerprint; the question row writes
it once (the `relevances` dict was already keyed by fingerprint).

### 3. Code checklist

- [x] `option_filter_fingerprint(option)` in `tricc_oo/serializers/xls_form.py`.
- [x] `generate_choice_filter` uses it for the option row and for the question row.
- [x] Fingerprint from the name-only structural key (`expression_structural_key`), not from `str()` of the bound condition.
- [x] No change to `generate_xls_form_export` (one choice row per `(list_name, value)` stays).
- [x] `CHANGELOG.md` (Fixed).

### 4. Tests

`tests/test_select_option_filter_instances.py` on
`tests/data/yaml/select_option_filter_instances.yaml`:
`test_every_fingerprint_reaches_the_conditional_option` checks that each fingerprint a
`mc_level_*` question row filters on is on the `high` row of its list. It fails before the
fix (instance 2's fingerprint is on no row).

### 5. Acceptance criteria

- Both `mc_level` rows filter on the same fingerprint, each with its own `${mc_val_Vv_n}`.
- The `high` choice row carries that fingerprint.
- Full suite and flake8 no worse than `develop`.

---

## Open questions

None.

## Decisions

- 2026-12-16: fingerprint from the original (authored) condition, not one choice list per
  instance nor duplicate choice rows (pyxform rejects duplicate choice names) (in conversation).
- 2026-12-16: fingerprint from the name-only structure of the option's TriccOperation
  (references by name), stable across instances and builds, rather than from the
  `base_instance` template copy (@delcroip, in conversation).
