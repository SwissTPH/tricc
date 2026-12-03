# A draw.io project without decision tables stops at `Zscore('wfh', …)`

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Issue**         | #134 |
| **Branch target** | `fix/dmn-builtin-zscore` → `refactor/code-quality` |
| **Scope**         | `converters/decision_table`, `data/anthro`, `DrawioStrategy` (projects without `tricc.yaml`) |
| **Related**       | `feature/20261123-dmn-instance-lookup.md` (built-in `wfa`, zscore on decision tables), `feature/20261123-decision-tables.md` (RFC #85/#96, `E_DMN_TABLE_UNKNOWN`), UAT of PR #132 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Since the decision tables (RFC #85/#96), the Global almanach child content (`L2/child` +
`L2/common`, draw.io, no `tricc.yaml`, no `tables/`) no longer builds. The build stops at the
weight-for-height z-score:

```
E_DMN_TABLE_UNKNOWN: node 'WFH' (lki_measurements_height) expression_reference: DMNFirst: no decision
table 'wfh' (tables: none). List tables/<id>.yaml files under decision_tables in tricc.yaml;
python -m tricc_oo.tools.drugs_js_to_tables converts a CHT drugs.js.
```

With that check bypassed, it stops at the first drug dose:

```
E_DMN_TABLE_UNKNOWN: node 'diazepam_dose' (ccc_start_danger_signs) expression_reference: DrugDosage:
no decision table 'diazepam'
```

The first message names `DMNFirst`, not the `Zscore` the author wrote. Neither message says
which command generates the drug tables from a `drugs.js`, or where `tricc.yaml` must be placed
for a draw.io project.

### Who is affected

Every draw.io project that calls `Zscore` / `Izscore` with a WHO chart other than `wfa`
(`wfh`, `wfl`, …) or calls `DrugDosage` without a `tricc.yaml` listing tables. All output
strategies: the check runs at load.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `Zscore('wfh', …)` uses the WHO weight-for-height table shipped with TRICC (as `wfa` already does), with a warning naming the node, the table and how to override it | Build stops: `E_DMN_TABLE_UNKNOWN … 'wfh'` |
| A project table with the same id replaces the built-in one | (unchanged) |
| A missing drug table stops the build with a message that names the generator command, the file to add and where `tricc.yaml` is read | The message names the command only in passing and not where `tricc.yaml` goes |

### How to reproduce

1. `python tests/build.py -i <global-almanach>/L2/child,<global-almanach>/L2/common -O OpenSRPStrategy`
   (or the UAT harness: `TRICC_UAT_DIRS=<global-almanach>/tests/uat python -m pytest tests/uat`).
2. Smallest case: a node with `Zscore('wfh', "p_sex", "height", "weight")` in a project with no
   tables (`tests/test_dmn_builtin_tables.py`).

### Out of scope

- Drug tables are clinical content: no built-in fallback. The project must provide them.
- The content's own gaps: `paracetamol_120` and `penicillin` are called but not in `L4/drugs.js`;
  `p_sex` answers `CHE.A.DE17` / `CHE.A.DE18`, which the WHO tables (`'male'` / `'female'`) do not
  match (a project table must override them; the build now says so with `W_DMN_INPUT_CODES`).
- A draw.io folder holding `tricc.yaml` without `interventions`: the folder scan of the `-i`
  folders also collects `tricc.yaml` and gives it to `DrawioStrategy` (separate issue).
- Size of the inlined `wfl` / `wfh` lookups in FHIR (about 2 MB of FHIRPath each): known
  limitation of `feature/20261123-dmn-instance-lookup.md`, made visible by these tables.

---

## Part II — Fix approach

### 1. Root cause

`converters/decision_table.py::resolve_table` falls back to `data/anthro.builtin_decision_table`,
but `data/anthro/registry.py` registered one chart only (`_LOADERS = {"wfa": …}`, "Future: wfl,
wfh, …"). `check_project_tables` (called at load from `check_project_calls`) therefore raises
for `wfh`. Using a built-in table is silent, so an author does not learn that a project table
could replace it. `bind_table_call` builds one generic message for every unknown table, with the
`DMNFirst` name of the zscore lookup.

### 2. Fix

- **Rule 1.** A `Zscore` / `Izscore` / `DMN` call to a table id the project does not define
  resolves to the built-in WHO child growth standard table of that id when there is one:
  `wfa`, `wfl`, `wfh`, `lhfa` (aliases `lfa`, `hfa`), `bfa` (`bmi`), `hcfa`, `acfa`, `tsfa`,
  `ssfa`. A project table with the same id wins (unchanged).
- **Rule 2.** `check_project_tables` logs, for each built-in table, once, at the first node that
  calls it: `W_DMN_TABLE_BUILTIN: node '<name>' (<activity>) calls decision table '<id>', which the
  project does not define: the WHO growth table '<id>' built into TRICC is used (inputs sex 'male' /
  'female' and x = <what x reads>; outputs l, m, s). To override it, add tables/<id>.yaml … and list
  it in tricc.yaml (decision_tables: [tables/*.yaml]): a project table with the same id wins.`
- **Rule 2b.** When such a `Zscore` / `Izscore` call on a built-in table passes as `sex` a
  reference to a select of the project whose option names include neither `male` nor `female`,
  `check_project_tables` also logs, once per table and sex reference:
  `W_DMN_INPUT_CODES: node '<name>' (<activity>) calls the built-in WHO table '<id>' with sex
  '<select>', which answers '<code>', …; the table expects 'male' / 'female' (compared as text). No
  row matches, so this z-score is always empty. Make '<select>' answer 'male' / 'female', or add
  tables/<id>.yaml with your codes in the sex column and list it in tricc.yaml …`. A project table
  of that id is not checked (its codes are the project's). A warning, not an error: the result is
  empty, not wrong. Mapping the codes in the project (`code_maps`, editor dialog) is proposed on
  SwissTPH/tricc-frontend#59.
- **Rule 3.** `E_DMN_TABLE_UNKNOWN` for a missing table names the call as written (`Zscore`,
  `DrugDosage`, …) and says how to add it: `tables/<id>.yaml` listed in `tricc.yaml`
  `decision_tables`, `tricc.yaml` read from the first `-i` folder, no CLI option for tables. For
  `DrugDosage` it adds the generator command
  (`python -m tricc_oo.tools.drugs_js_to_tables drugs.js tables/ [--weight-concept …] [--age-concept …]`);
  for `Zscore` / `Izscore` it lists the built-in WHO tables.
- **Data.** The LMS points come from the WHO SMART guidelines anthro CQL library (the source
  of `wfa.json`), one JSON file per table in `tricc_oo/data/anthro/` (package data `*.json`),
  documented in `tricc_oo/data/anthro/SOURCES.md`. `wfl` / `wfh` equal the CHT `wfl.js` /
  `wfh.js` of the Global almanach (whose `wfh.js` lacks 42 female points).

### 3. Code checklist

- [x] `data/anthro/*.json`: `wfl`, `wfh`, `lhfa`, `bfa`, `hcfa`, `acfa`, `tsfa`, `ssfa`.
- [x] `data/anthro/registry.py`: `WHO_TABLES`, `WHO_TABLE_ALIASES`, one loader per table,
  `builtin_table_x`; age tables end at the `wfa` bound, length tables one step past the last point.
- [x] `data/anthro/SOURCES.md`: source, provenance, licence note.
- [x] `converters/decision_table.py`: `unknown_table_message`, `builtin_table_warning`,
  `_zscore_table` (zscore checks its table under its own name), warning in `check_project_tables`.
- [x] `converters/decision_table.py`: `builtin_sex_codes_warning`, `_zscore_sex_arguments`,
  `_warn_builtin_sex_codes` (`W_DMN_INPUT_CODES`, rule 2b) called from `check_project_tables`.
- [x] Docs: `docs/tricc-elements.md` (built-in tables, the warning, the message),
  `docs/codebase-inventory.md`.

### 4. Tests

`tests/test_dmn_builtin_tables.py` (failed before the fix for the reasons above):

- every WHO table is built in, first female point equal to the WHO value; the aliases;
- `Zscore('wfh', …)` evaluated: median weight gives 0, another weight the LMS formula;
- `check_project_tables` with a `Zscore('wfh', …)` node and no tables: returns `{'wfh'}`, one
  `W_DMN_TABLE_BUILTIN` naming the node, the table, `tables/wfh.yaml`, `tricc.yaml` and the sex values;
- a project table `wfh` wins, no warning;
- `p_sex` answering `CHE.A.DE17` / `CHE.A.DE18` with `Zscore('wfh', "p_sex", …)`: one
  `W_DMN_INPUT_CODES` naming the node, the table, the codes found and `'male'` / `'female'`, "always
  empty" and `tables/wfh.yaml`; none when `p_sex` answers `male` / `female`, none with a project `wfh`;
- `Zscore('nope', …)`: `E_DMN_TABLE_UNKNOWN` listing the built-in tables;
- `DrugDosage('diazepam', …)` with no tables: the message names the node, the generator command,
  `tables/diazepam.yaml`, `decision_tables: [tables/*.yaml]` and the first `-i` folder.

### 5. Acceptance criteria

- The Global almanach child build passes the `wfh` / `wfl` / `wfa` z-scores with three
  `W_DMN_TABLE_BUILTIN` warnings (and `W_DMN_INPUT_CODES` for `p_sex`) and stops at
  `DrugDosage('diazepam', …)` with the new message.
- With the drug tables generated and listed in `tricc.yaml`, the build gets past the decision
  tables check.
- `pytest` green, `flake8` clean on the touched files.

---

## Open questions

None.

## Decisions

- 2026-12-03: approved in conversation (@delcroip): built-in WHO z-score tables with a
  `W_DMN_TABLE_BUILTIN` warning, a project table with the same id wins; no built-in drug tables,
  a clearer error instead; frontend mirroring reported, not changed.
- 2026-12-03: tables taken from the WHO SMART anthro CQL (complete) rather than the Global
  almanach JS (`wfh.js` misses 42 female points); values identical where both exist.
- 2026-12-03: aliases `lfa` / `hfa` → `lhfa` and `bmi` → `bfa`, ids as written (recommendation accepted).
- 2026-12-03: source and licence (@delcroip): the TRICC tables were made by @delcroip from the WHO Anthro reference data (https://github.com/WorldHealthOrganization/anthro), with WHO approval for use in the scope of EMCARE; age is in days up to 60 days, then weeks for the first months, then months. `SOURCES.md` records this. WHO AnthroPlus (https://github.com/WorldHealthOrganization/anthroplus, 5–19 years) could add school-age tables later (separate change).
- 2026-12-03: (@delcroip, "expected code could be in the warning") a z-score on a built-in table
  whose sex select answers neither `male` nor `female` gets a dedicated `W_DMN_INPUT_CODES` warning
  naming the codes found and expected (rule 2b). Project code mapping (`code_maps`) is left to the
  proposal on SwissTPH/tricc-frontend#59.
