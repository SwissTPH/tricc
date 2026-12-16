# Bug: table functions, built-in tables and their messages are hard-coded in tricc_oo instead of the shared lang package

| Field             | Value                                                                                                   |
| ----------------- | ------------------------------------------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-16, in conversation)                                                      |
| **Issue**         | #139                                                                                                    |
| **Branch target** | `fix/139-builtin-tables-lang` → `develop`                                                               |
| **Scope**         | `tricc_oo/lang` (`functions.json`, new `tables.json`, `errors.json`, `VERSION`, `CHANGELOG.md`), `tricc_oo/models/decision_table.py`, `tricc_oo/data/anthro/registry.py`, `tricc_oo/converters/decision_table.py`, new `tricc_oo/converters/lang_data.py` |
| **Related**       | #134 / PR #135 (built-in WHO tables, `W_DMN_TABLE_BUILTIN`, `E_DMN_TABLE_UNKNOWN` hints); frontend issue SwissTPH/tricc-frontend#103 `builtin-tables-lang` (the editor side, with the full design); `feature/20261125-expression-languages.md`; `feature/20261123-decision-tables.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

DrawTRICC and the export disagree about growth-chart and drug-table calls:

- The editor does not check `Zscore('<chart>', …)` at all.
- The editor rejects `DMN('wfh.l', …)`, which the export accepts.
- The editor's unknown-table message lacks the hints that #135 added: the list of built-in charts,
  and the `drugs_js_to_tables` generator.

The cause on this side is that the facts the editor would need are in Python code, not in the
shared lang package that the editor pins (`tricc_oo/lang`, copied by its `sync-lang.mjs`).

### Who is affected

Authors using DrawTRICC with `Zscore` / `Izscore` or `DrugDosage`, and maintainers keeping the two
lists and the messages in step.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Which functions take a table id, the `DrugDosage` binding, the built-in table ids and inputs, and the table message texts live in `tricc_oo/lang` and are read by both sides | `TABLE_FUNCTIONS` and `BUILTIN_ALIASES` are in `models/decision_table.py` (and again in the editor); `WHO_TABLES` / `WHO_TABLE_ALIASES` are in `data/anthro/registry.py`; the messages are in `converters/decision_table.py` |
| `functions.json` says that the first argument of `Zscore` is a table id, and that `DrugDosage` binds `table, age, weight` | `chart` is a plain `String`; `DrugDosage` has variadic `inputs`; the z-score `x` param is called `age`, which is wrong for `wfl` / `wfh` |

### How to reproduce

1. On `develop`, `grep -n "TABLE_FUNCTIONS\|BUILTIN_ALIASES" tricc_oo/models/decision_table.py`, then the
   same constants in tricc-frontend `packages/core/src/decision-table/`.
2. `tricc_oo/lang/functions.json`: the `Zscore` and `DrugDosage` entries.

### Out of scope

- The WHO data rows (`tricc_oo/data/anthro/*.json`, GPL-3). They stay where they are and are not
  copied into the lang package.
- Mapping project sex codes (coded inputs, `code_maps`): proposed on SwissTPH/tricc-frontend#59.

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/lang` (1.1.0) holds the grammars, the function catalogue, the meaning rules and the CQL
construct messages, but not the decision-table facts.

#135 added the built-in tables and the per-function hints in Python only:

- `registry.py::WHO_TABLES`, `WHO_TABLE_ALIASES`, `builtin_table_x`;
- `decision_table.py::unknown_table_message`, `builtin_table_warning`;
- `_zscore_table` tests `name in ("Zscore", "Izscore")`.

### 2. Fix

Lang package 1.2.0 (additive; 1.1.0 already shipped `Retrieve`, the npm package and the schema). The full design, with examples, is in the frontend issue, Part II
§2.1–2.3.

- **`functions.json`.**
  - `"table": "decision" | "growth"` on the table-id param of `DMN`, `DMNFirst`, `DMNList`,
    `DrugDosage` (`decision`) and `Zscore`, `Izscore`, `ZScore`, `iZScore` (`growth`).
  - `"alias_of": "DMN", "binds": ["table", "age", "weight"]` on `DrugDosage`.
  - `"lms": true` on the z-score functions.
  - Rename the param `age` to `x`.
- **`tables.json`** (new): one entry per built-in table: id, aliases, kind `growth`, hit policy,
  inputs (`sex` with `codes` `male` / `female`, system administrative-gender; `x` with what it reads
  and its range), outputs `l`, `m`, `s`, and the source. **No rows.**
- **`errors.json` `messages`:** `E_DMN_TABLE_UNKNOWN`, `W_DMN_TABLE_BUILTIN` (and `E_DMN_LMS_COLUMNS`),
  each with severity, a `text` with `{placeholders}`, `fix.export` / `fix.editor`, and `hints` keyed
  by function name or table kind. A shared vector of rendered cases goes with it.
- **Readers.**
  - `models/decision_table.py`: `TABLE_FUNCTIONS` and `BUILTIN_ALIASES` come from `functions.json`.
  - `registry.py`: `WHO_TABLES`, aliases and `builtin_table_x` come from `tables.json`, which maps
    each id to its data file.
  - `decision_table.py`: both messages are rendered from `errors.json` with the `export` fix (the
    node label prefix stays local). `_zscore_table` uses the `growth` kind.
- **Texts unchanged.** The rendered texts equal those of #135, so `tests/test_dmn_builtin_tables.py`
  passes unchanged.

### 3. Code checklist

- [x] `tricc_oo/lang`: `functions.json`, `tables.json`, `errors.json` `messages` + `message_cases`,
      `VERSION` / `package.json` 1.2.0 (`tables.json` in `files`), `CHANGELOG.md`, `README.md` table row;
      the generated parsers' `# tricc-lang` header line.
- [x] `tricc_oo/converters/lang_data.py` (new): the plain readers (`load_lang_json`, `lang_version`,
      moved from `converters/lang.py`, which re-exports them, so models read the package without
      importing ANTLR); `table_functions`, `growth_functions`, `table_kind`, `builtin_aliases`,
      `builtin_tables`, `builtin_input`, `input_reads`, `input_codes`, `render_message`.
- [x] Readers: `models/decision_table.py` (`TABLE_FUNCTIONS`, `BUILTIN_ALIASES`),
      `data/anthro/registry.py` (`WHO_TABLES`, `WHO_TABLE_ALIASES`, the age bins from `x` `unit: d`,
      the built-in columns, `builtin_sex_codes`), `converters/decision_table.py`
      (`unknown_table_message`, `builtin_table_warning`, `W_DMN_INPUT_CODES` expected codes,
      `check_lms_columns`). No string list stays in Python.
- [x] `docs/tricc-elements.md`, `docs/codebase-inventory.md`.
- [ ] Tell the frontend (SwissTPH/tricc-frontend#103): the commit to `sync-lang.mjs --from`.

Rendering rule (`errors.json` `messages_description`): `text`, then `fix.<surface>`, then the first
hint found under the caller's keys (function name, then the table kind), else `hints.default`; a
hint is a text or an object by surface. Parts joined with one space, then `{placeholders}` filled.
`E_DMN_TABLE_UNKNOWN`'s "The DrawTRICC table editor writes these files." is `hints.default.export`.

`E_DMN_LMS_COLUMNS`: a growth call binds sex and x to the table's first two inputs, so a project
table read by `Zscore` / `Izscore` must have the inputs `sex`, `x` first, in that order, and the
outputs `l`, `m`, `s`; the message names the missing ones.

### 4. Tests

- [x] `tests/test_builtin_tables_lang.py`: lang 1.2.0; `TABLE_FUNCTIONS` and `BUILTIN_ALIASES` equal
      the catalogue's; the z-score params; every catalogue function with a `table` param gives
      `E_DMN_TABLE_UNKNOWN` through `check_project_tables`; every `growth` entry has its data file and
      the reverse; the registry equals `tables.json` (texts of #135); the `message_cases` vector;
      both surfaces per message; `E_DMN_LMS_COLUMNS`.
- [x] `message_cases` export texts were generated and compared against the #135 functions before
      they were replaced.
- [x] `tests/test_dmn_builtin_tables.py` (#135) passes unchanged; `tests/test_lang_catalogue.py`
      entry shape accepts `table`, `description`, `lms`, `alias_of`, `binds`.
- [x] Full suite: the same 7 failures and 27 errors as `develop` (DHIS2, OpenMRS, YAML edge labels),
      none new.

### 5. Acceptance criteria

- `tricc_oo` reads every fact listed above from `tricc_oo/lang`, and the lang version is 1.2.0.
- The build output and the messages are identical to #135 for the same input.

---

## Open questions

None.

## Decisions

- 2026-12-16: #135 is merged; branch from `develop` (former open question 2) (user).
- 2026-12-16: the lang package was already bumped to 1.1.0 for other changes; this fix makes it 1.2.0 (user).
- 2026-12-16: `tables.json` is a new file, not a section of `functions.json` (former open question 1).
- 2026-12-16: approved, implement now (user).

🤖 Generated with [Claude Code](https://claude.com/claude-code)

