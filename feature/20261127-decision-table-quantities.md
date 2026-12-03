# Decision tables: quantities and units

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Approved (2026-11-27, frontend RFC #70) |
| **Branch target** | `feature/decision-table-quantities` → `develop` |
| **Scope**         | `models` (`decision_table`, new `ucum`, `TriccQuantity`), `converters/cql_to_operation` (`visitQuantity`), `converters/decision_table` (expansion), `XLSFormStrategy` (instance lookup), `serializers/dmn_js` |
| **RFC**           | SwissTPH/tricc-frontend#70 |
| **Related** | `tricc-frontend/feature/20261127-decision-table-quantities.md` (the editor side; this file mirrors its `tricc_oo` part), `feature/20261123-decision-tables.md` (the format and the expansion this extends), `feature/20261123-dmn-instance-lookup.md` (large tables as ODK instances) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

A dosing table compares a weight or an age and returns a dose, but its columns do not say in
which unit. A weight asked in grams, or an age in days, passed to a table written in kg or
months gives a wrong dose without any warning, and the dose itself has no unit the form can
show or compare.

### What changes for an author

- A table column can be a **quantity** with a unit (UCUM: `kg`, `g`, `mo`, `a`, `Cel`, `mL`,
  `mg`). Cells stay numbers, read in the column unit.
- A question with a unit (a quantity question in grams), or a literal such as `2 'a'`, passed to
  a column in another unit of the same kind is converted in the form; a unit of another kind
  (a temperature to a weight column) stops the build with an error that names the call.
- A quantity output gives the dose in its unit; comparing it with a quantity (`>= 1500 'uL'`
  on a `mL` dose) converts the literal.
- Tables without units build exactly as before.

### Out of scope

- Units in cells, mixed units in one column, quantity arithmetic in general expressions.
- Reading the unit a FHIR `Quantity` answer carries at run time: the question's declared unit
  is used.

---

## Part II — Technical specification

### 1. Design

- **Format** (`tricc_oo/models/decision_table.py`): `TABLE_COLUMN_TYPES` gains `quantity`,
  `TableColumn.unit` is read and written after `type` (byte-stable with the editor). A
  quantity column is numeric for the cell parser. `E_DMN_UNIT` (at load): a quantity column
  without a unit or with a unit that is not UCUM, a unit on another column type.
- **Units** (`tricc_oo/models/ucum.py`): `validate_unit`, `convert`, `same_kind`, `affine`
  (`target = source * factor + offset`), conversions rounded to 12 significant digits. A thin
  wrapper over the **`ucumvert`** library (0.3.3, pinned exactly; it parses the full UCUM
  grammar with Lark and converts with a Pint registry of the UCUM atoms); it must give the
  editor's results on the shared vectors
  `tests/data/decision_tables/units.json` (copied unchanged from
  `packages/core/src/decision-table/__vectors__/`).
- **Evaluation** (tests, parity): an input may be a `Quantity(value, unit)` (or the vectors'
  `{"value", "unit"}`); `convert_input` converts it to the column unit, then an `integer`
  column floors; an input that cannot be converted is tested as "not entered" and reported
  by `input_problems` (`E_DMN_UNIT`).
- **Quantity literals**: `TriccQuantity` (a `TriccStatic` with a `unit`) is converted by the
  expansion below, but the CQL profile (`tricc_oo/lang/cql/tricc_cql.g4`, expression-languages)
  refuses `11500 'g'` and `3 days` in a form (`E_CQL_PROFILE`), so an expression cannot write
  one yet (implementation note 2026-12-03).
- **Expansion** (`converters/decision_table.py`): before the `IFS` / `LIST_IF` expansion, each
  argument to a quantity column is put in the column unit:
  - a quantity literal is folded with conversion;
  - a reference to a quantity question in another unit (`question_units`: `unit_code` when the
    system is UCUM or unset, else a UCUM `unit`) becomes `ref * factor (+ offset)`;
  - a plain number or another expression is read in the column unit;
  - not convertible: `E_DMN_UNIT`, with the call named.
  A `null` cell tests the question, not the converted value (`conversion_source`); the ODK
  instance lookup does the same (`if(${q}='','',${q}*f)`). `DMN_CALL` arguments (CHT library,
  instances) are the converted values. A quantity literal beside a call whose output is a
  quantity is converted to that output's unit.

### 2. Validation and errors

`E_DMN_UNIT`: a column unit missing or not UCUM, a unit on a non-quantity column, an
argument or a compared literal whose unit cannot be converted.

### 3. Tests

`tests/test_decision_tables.py`: the shared `units.json` vectors (valid, invalid,
conversions, incommensurable), the extended `tables.json` (the `diazepam_quantity` cases:
evaluation, expansion with references and literals, the CHT library with converted
arguments), round trip of quantity columns, `visitQuantity`, comparison with a quantity
literal, `null` cells on converted arguments, and end to end on
`tests/data/projects/decision_table_quantities/` (`XLSFormStrategy`, inline and instance).

### 4. Phases

1. Model, units, evaluation, vectors.
2. `visitQuantity`, expansion with conversion, instance lookup, docs.

---

## Open questions

None.

## Implementation notes (2026-11-27)

- UCUM library: `ucumvert` 0.3.3 (exact pin in `pyproject.toml` and `requirements.txt`; it
  brings `pint` and `lark`). It validates and converts full UCUM, as `@lhncbc/ucum-lhc` does
  in the editor, and agrees with it on every shared vector. `ucumvert` 0.3 needs Python 3.11,
  so `requires-python` is now `>=3.11` (Python 3.10 reached end of life in October 2026). The
  registry is built on first use (about 0.3 s).
- XLSForm has no `quantity` question type (`TriccNodeQuantity` is skipped with a warning by
  `XLSFormStrategy`), so ODK and CHT forms only get conversions from literals; FHIR reads a
  quantity answer as `(….value).toDecimal()`, which is empty for a FHIR `Quantity` — a
  pre-existing gap for any quantity question used in arithmetic, not specific to tables.
- `dmn.unit_assumed` (a plain number to a quantity column) is an editor warning only; the
  export reads the number in the column unit without logging.

## Implementation notes (2026-12-03, port onto develop, #147)

- `develop` binds table calls with `call_binding` and expands them when the node holding them
  is instantiated (`visitors/calls.py`). The units go with the binder: `CallState.units`
  (`question_units` of the project) is passed to `expand_decision_tables` →
  `expand_bound_call`, which puts each argument in its column unit; the load check
  (`check_table_calls`) raises `E_DMN_UNIT` on a passed argument.
- Quantity literals: the CQL profile, approved after this spec, refuses them. The profile is
  kept; `visitQuantity` stays refused and the tests build `TriccQuantity` directly. The
  fixture project passes `24` (months) and compares the result with `1.5` (mL).
- XLSForm now writes a quantity question as `decimal` (it was skipped with a warning), so the
  conversion of a quantity question reaches ODK and CHT forms.

## Decisions

- 2026-11-26: no CQL-style units in cells; the unit is on the column (@delcroip)
- 2026-11-26: one UCUM implementation shared with concept units and later the CQL parser;
  `tricc_oo` uses a Python equivalent tested on the same vectors (@delcroip)
- 2026-11-27: `tricc_oo` uses a maintained UCUM library (`ucumvert`), not its own converter
  (@delcroip)
- 2026-11-27: approved with frontend RFC #70 (@delcroip)
