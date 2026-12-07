# Bug: OpenSRP CQL does not translate: populate reads and select tests are untyped

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-07; reported by the tricc-ab session from the BKM test app) |
| **Branch target** | `fix/cql-typed-populate-reads` → `develop` |
| **Scope**         | `FHIRStrategy` (`_populate_reference`, `_typed_populate_read`, `_cql_node_reference`, `tricc_operation_selected` / `not` / `coalesce`), `converters/fhir/populate_helper` (`populate_logic_type`, encounter select_multiple read), `converters/fhir/repeat_helper` (`GetEncounterObservationCodes`) |
| **Related** | `fix/20260929-cql-initial-expression-on-device.md` (typed item reads), `fix/20260930-helper-cql-compile.md`, `feature/20261125-requires-and-implied-retrievals.md` §4 (Helper populate defines), `feature/20260929-cql-populate-wiring.md` §10 (select_multiple) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

On the BKM app (cqf-fhir-cql 3.8.0), the Global ALMANACH OpenSRP forms open blank: the CQL does
not translate, so every CQL `initialExpression` is empty. cql-to-elm 3.12 on the export of
develop: 23 of the 29 libraries of the 5 packages fail; `child`, `child_after_test` and `yi`
fail entirely, because their Helper fails and every library includes it.

| Error | Cause |
| ----- | ----- |
| `Coalesce(String, choice<…>)`, `In(String, choice<…>)` | a populate read used in logic (a condition, a select test, an inherited value) is the raw `Observation.value[x]`; only a read that seeds an item was converted |
| `IsTrue(String)` | a diagnosis read (`concept_type: Condition`, no data type) converted to the option code, not a Boolean |
| `In(String, String)` | `'opt' in x` on a select_one, which is one code |
| `Not(Decimal)` | `not a < 12`: CQL `not` binds tighter than the comparison |
| `Coalesce(String ×6)` | CQL Coalesce takes 2 to 5 arguments; the operands also repeated |

### Who is affected

Every OpenSRP / FHIR export whose logic reads a populate value, tests a select option, negates a
comparison or merges more than 5 versions of a value.

## Part II — Fix

- **Typed populate reads.** `_typed_populate_read`: the Helper define of a populate read is
  converted from `Observation.value[x]`, to the item's type when it seeds an item (as before),
  else to the type the logic compares it with: `populate_logic_type` (Boolean for a boolean, a
  diagnosis or its `pre_final.` answer; the option code for a select; else by `data_type`), then
  the item's type.
- **select_multiple.** In the encounter, a select_multiple is read as the list of its option
  codes, `GetEncounterObservationCodes(code)` (one Observation per ticked option; null when
  none, so `Coalesce` falls through), both as a populate (`@<concept>.codes`) and as a reference
  to the question. The history read stays the space-separated codes.
- **SELECTED.** A select_one is one code: `x = 'opt'`; a select_multiple list: `'opt' in x`; a
  history select_multiple (text): `'opt' in Split(x, ' ')`.
- **NOT** writes `not (x)`. **COALESCE** keeps each operand once and passes more than 5 as a
  list, `Coalesce({…})`.

## Tests

`tests/test_cql_typed_populate_reads.py` pins each rule. Global ALMANACH OpenSRP (5 packages,
`global.tricc` at 7618cc6): 29 of 29 libraries translate with cql-to-elm 3.12 (was 6 of 29).
