# Decision-table range lookups fail in Enketo

| Field             | Value                                                                      |
| ----------------- | -------------------------------------------------------------------------- |
| **Status**        | Implemented                                                                |
| **Approved**      | Approved (2026-12-29, in conversation)                                     |
| **Branch target** | `fix/dmn-range-precedence` → `develop`                                     |
| **Scope**         | `XLSFormStrategy` → `XLSFormCDSSStrategy` → `XLSFormCHTStrategy`, `FHIRStrategy` (`serializers/dmn_instance`) |
| **Related**       | `feature/20261123-dmn-instance-lookup.md`, `fix/20261227-inline-decision-table-limit.md` |

---

## Part I — Issue analysis

### Symptoms

A form with a dose table read by weight or age ranges stops in Enketo (CHT, ODK web forms) with:

```
FormLogicError: Could not evaluate: /model/instance[@id="dmn_paracetamol_syrup_oral"]/root/item[(i0_k='a' or (i0_k='r' and … number( …/CHE_B6_DE07 )>=i0_lo and (i0_hi_k='n' or …
```

Where the form does not stop, a range lookup can silently return the wrong row (or none).

### Who is affected

Every XLSForm output (ODK, CDSS, CHT) of a project whose decision tables have range cells and are
read from a secondary instance: in Global ALMANACH, 17 lookups in the child forms, 3 in the young
infant form. ODK Collect (JavaRosa) reads the same forms correctly; pyxform validation passes.

### Expected vs actual

| Expected                                   | Actual (Enketo)                                           |
| ------------------------------------------ | --------------------------------------------------------- |
| Paracetamol syrup dose for weight 25 kg: 12 | Form logic error; without a bracket after `and`: empty    |

### How to reproduce

1. Build Global ALMANACH with `-O XLSFormStrategy`, open the child form in Enketo / CHT.
2. Or evaluate `item[number(w)>=i0_lo and (i0_hi_k='n')]` with openrosa-xpath-evaluator 2.0.13.

### Out of scope

- The z-score lookups (`wfa`, `wfh`, `wfl`): same code, now bracketed too, nothing else changes.

---

## Part II — Fix approach

### 1. Root cause

`_bound` in `tricc_oo/serializers/dmn_instance.py` writes a bound test as
`number(x)>=i0_lo` and `input_predicate` joins the tests with ` and `. That is valid XPath 1.0, but
openrosa-xpath-evaluator (Enketo, CHT 5.2) gives the comparison after a function call a lower
precedence than `and`: it reads `number(x)>=i0_lo and (…)` as `number(x) >= (i0_lo and (…))`,
then hands the browser `i0_loand(false())`, which is not XPath. Without a `(` after the `and` it
evaluates the wrong test.

### 2. Fix

Rule: every bound comparison of a lookup predicate is bracketed on its own,
`(number(x)>=i0_lo)`, in every output language. Harmless in JavaRosa, FHIRPath and CQL.

### 3. Code checklist

- [x] `_bound` brackets the comparison.
- [x] Pinned expressions in `tests/test_dmn_instance.py` and `tests/test_table_contract.py`.

### 4. Tests

- `tests/test_dmn_instance.py::test_each_bound_test_is_bracketed`: a table with inclusive,
  exclusive and open bounds on a decimal and an integer input; each bound test is bracketed, and
  the lookup still matches the evaluator. Fails before the fix.

### 5. Acceptance criteria

- Global ALMANACH XLSForm lookups evaluate in openrosa-xpath-evaluator 2.0.13 without error and
  give the lxml (XPath 1.0) result (checked on 2026-12-29: 0 errors, previously 70 of 85 in the
  child form).
- Full `pytest` green.

---

## Open questions

None.

## Decisions

- 2026-12-29: bracket in the shared serializer, not per strategy (in conversation)
