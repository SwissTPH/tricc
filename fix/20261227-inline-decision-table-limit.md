<!-- fix: slug=inline-decision-table-limit -->

# FHIR's inline decision-table limit is never checked

| Field             | Value                                                                                     |
| ----------------- | ----------------------------------------------------------------------------------------- |
| **Status**        | Approved (2026-12-27, in conversation)                                                    |
| **Issue**         | —                                                                                         |
| **Branch target** | `fix/inline-decision-table-limit` → `develop` (stacked on #213)                           |
| **Scope**         | `converters/capabilities` (load-time check), `converters/decision_table`, `FHIRStrategy`  |
| **Related**       | `feature/20261125-output-capabilities.md` (§4 `W_OUTPUT_LIMIT`), `feature/20261123-dmn-instance-lookup.md`, `fix/20261209-fhir-decision-table-contained-lookup.md`; review of #211 (finding 8) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The FHIR capability statement says a decision table of more than 50 rows written inline deserves a
warning (`W_OUTPUT_LIMIT`), and a project can lower that limit in its own statement. No such
warning is ever given for FHIR, whatever the table size or the limit. A separate, hard-coded
"more than 50 rows" log warning exists for outputs that write every table inline, and ignores the
declared limit.

### Who is affected

Authors building FHIR or OpenSRP with a project capability statement, and deployments that
declare a stricter limit (an in-house FHIR statement with `inline_decision_table_rows: 5`).

### Expected vs actual

| Case (FHIR, limit 5, 9-row table)                         | Expected        | Actual  |
| --------------------------------------------------------- | --------------- | ------- |
| calculation, table small enough for FHIRPath to inline it | `W_OUTPUT_LIMIT` | nothing |
| calculation in a CQL library                              | `W_OUTPUT_LIMIT` | nothing |
| `DMNList` call (FHIRPath has no lookup for lists)          | `W_OUTPUT_LIMIT` | nothing |
| large table read from the contained `Parameters`          | nothing         | nothing |

### How to reproduce

1. The `tests/data/projects/capabilities` fixture with the current built-in FHIR statement (it
   declares `decision_table_calls`) and a child statement with `inline_decision_table_rows: 5`.
2. Build FHIR: no warning for `DMN('diazepam', …)` (9 rows).

### Out of scope

- Declaring a limit for DHIS2, OpenMRS or HTML (they write every table inline): a change to their
  published statements, left as open question 1.
- `Zscore` / `Izscore` (built-in LMS tables) are not checked against the limit, as before.

---

## Part II — Fix approach

### 1. Root cause

`converters/capabilities._check_expression` skips the limit as soon as the statement has the
`decision_table_calls` feature, assuming an output that keeps calls never writes a table inline.
FHIR keeps calls yet writes them inline in CQL, for `rule_order`, and for small tables
(`FHIRStrategy.table_call_expression`). Separately, `converters/decision_table.INLINE_WARNING_ROWS
= 50` logs at expansion time for outputs that do not keep calls, a second, undeclared limit.

### 2. Fix

Rule: a `DMN` / `DMNFirst` / `DMNList` call gives `W_OUTPUT_LIMIT` when the statement declares
`limits.inline_decision_table_rows`, the table has more rows than that, and the output writes the
call inline, that is when

- the statement has no `decision_table_calls` (every call is expanded), or
- the expression is in the `library` context (CQL writes the expansion), or
- the policy is `rule_order` (`DMNList`, or a table whose hit policy is `rule_order`), or
- the table has at most `decision_table_max_inline_rows` (tricc.yaml, default 10) valid rows.

The declared limit is the only source: `INLINE_WARNING_ROWS` and its expansion-time log go. An
output that declares no limit has none.

### 3. Code checklist

- [x] `capabilities._table_call` (id, table, policy) replaces `_table_rows`
- [x] `capabilities._written_inline` and the rule in `_check_expression`
- [x] remove `decision_table.INLINE_WARNING_ROWS` and its log in `expand_bound_call`
- [x] `docs/expression-languages.md`: where `W_OUTPUT_LIMIT` applies

### 4. Tests

`tests/test_inline_table_limit.py`, with the 9-row `diazepam` fixture table and the built-in FHIR
statement (limit lowered to 5): warning for a small kept table, in a library, for `DMNList` and in a
condition; none for a table read from `Parameters`, with the built-in limit of 50, or for an output
that declares no limit; an inline-only output is checked against a declared limit; the constant is
gone. `tests/test_capability_check.py` is unchanged and passes.

### 5. Acceptance criteria

- FHIR gives `W_OUTPUT_LIMIT` wherever it writes an over-limit table inline, and only there.
- No limit is written in code: the statements declare it.

---

## Open questions

1. Should DHIS2, OpenMRS and HTML declare `inline_decision_table_rows: 50`, to keep the warning the
   expansion-time log gave for them (in projects with an active statement)? Recommendation: yes, in a
   later statement release; deferred, it changes published packages.

## Decisions

- 2026-12-27: the constant goes rather than becoming a default, so the published statement is the
  only place a limit is set (user: "the constant goes or becomes the default").
