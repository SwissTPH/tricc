# Bug: a draw.io input folder that holds tricc.yaml fails with "XMLSyntaxError: Start tag expected"

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/drawio-folder-tricc-yaml` → `refactor/code-quality` |
| **Scope**         | CLI / runner (`tricc_oo/runner.py`: `build_grouped_jobs`), `DrawioStrategy`, `YamlStrategy` |
| **Related**       | Found by the fix of the built-in WHO z-score tables (`fix/20261203-dmn-builtin-zscore.md`, open point 3). `feature/20261123-decision-tables.md`. Reproduced on `origin/refactor/code-quality` at `36180f5` by `tests/test_drawio_folder_project.py`. |
| **Issue**         | #137 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

A draw.io project is built from its folder (`tricc -i <folder>` or `python tests/build.py -i <folder>`).
The author adds decision tables the documented way: a `tricc.yaml` next to the drawings with
`decision_tables: [tables/*.yaml]`, and the tables in `tables/`. The `E_DMN_TABLE_UNKNOWN` message
tells authors to do exactly this. The build then stops before reading any drawing:

```
lxml.etree.XMLSyntaxError: Start tag expected, '<' not found, line 1, column 1
```

The message names no file. The cause is that `tricc.yaml` is read as if it were a drawing.

### Who is affected

- Every draw.io project built from a folder that holds a `tricc.yaml` without `interventions`
  (for example one that only lists `decision_tables`, `terminology` or `output_strategies`), with both
  the `tricc` command and `tests/build.py`, for every output.
- Any other `.yaml` / `.yml` file in that folder (a table listed at the top level, a YAML activity) fails the
  same way.
- YAML projects without interventions: `tricc.yaml` and top-level tables are read as activities and give
  an "Invalid YAML activity definition" error in the log (the build goes on).
- Projects with `interventions` are not affected: their `activity` globs are filtered by extension.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `tricc.yaml` is read as the project configuration, `tables/*.yaml` as decision tables, the `.drawio` files as drawings; the build succeeds. | `tricc.yaml` is also given to the draw.io reader, which fails with `XMLSyntaxError: Start tag expected`. |
| A file the input strategy cannot read is skipped, with a message that says why. | The draw.io reader gets it and fails without naming it. |

### How to reproduce

1. A folder with `dosing.drawio` (a calculate `DMN('diazepam', "weight", "age_in_months")`),
   `tables/diazepam.yaml`, and `tricc.yaml`:

   ```yaml
   title: Draw.io decision tables
   decision_tables:
     - tables/*.yaml
   ```

   (fixture `tests/data/projects/drawio_decision_tables/`).
2. `python tests/build.py -i <folder> -o out -O XLSFormStrategy`, or `tricc -i <folder> -o out -O XLSFormStrategy`.
3. Both fail with `XMLSyntaxError: Start tag expected, '<' not found, line 1, column 1`.
4. Workaround: pass the `.drawio` files instead of the folder (`-i <folder>/dosing.drawio`). The
   project root and `tricc.yaml` stay the same, the tables are read and the build succeeds.

### Out of scope

- Mixing draw.io and YAML activities without `interventions`. One input strategy reads all files;
  mixing needs an intervention with an `activity` mapping (`{DrawioStrategy: [...], YamlStrategy: [...]}`).
  The skip message says so.
- `tricc.yaml` `blocks` in a project without interventions (blocks are read with interventions only).
- DrawTRICC (tricc-frontend) does not import `.drawio`, so `scripts/check-tricc-project.mjs` on such a
  folder reports the table concepts as unknown. That is the editor's scope.

---

## Part II — Fix approach

### 1. Root cause

`runner.build_grouped_jobs`, branch without `interventions`. The files come from
`runner.collect_local_files` (the `tricc` command) or from the folder listing in `tests/build.py`
(passed as `precollected_files`). Both list the top level of each `-i` folder with every input
extension of every registered strategy (`.drawio`, `.yaml`, `.yml`), so `tricc.yaml` and any top-level
YAML are in the list. The list goes as is to the single input strategy (`DrawioStrategy` by default),
whose `load` parses every file as draw.io XML (`read_drawio`) and raises `XMLSyntaxError`.

With `interventions`, `resolve_segment_globs` filters each glob by the strategy's own extensions
(`valid_exts_for_strategy`), so that path is not affected. Tables in `tables/` are not listed (the
listing is one level deep); a table listed at the top level is.

### 2. Fix

Rule: in a project without `interventions`, the input strategy gets, in the collected order, only the
files that

- are not named `tricc.yaml` / `tricc.yml`;
- are not one of the project's local `decision_tables` files (resolved from the project root);
- end with an extension the strategy declares (`file_extensions`). A strategy that declares none gets
  every remaining file.

A file left out for its extension is logged as a warning naming the file, the strategy, the extensions
it reads, and how to mix strategies (an intervention `activity` mapping). Project files are left out
silently (debug log). The filter sits in `build_grouped_jobs`, so `tricc` and `tests/build.py` share it.
The folder listing itself is unchanged.

### 3. Code checklist

- [x] `tricc_oo/runner.py`: `select_input_files(files, input_strategy, skip)` and `project_files(in_filepath, project_config)`; `build_grouped_jobs` applies them when there are no interventions.
- [x] Fixture `tests/data/projects/drawio_decision_tables/` (`dosing.drawio`, `tricc.yaml`, `tables/diazepam.yaml`).
- [x] Docs: `docs/tricc-elements.md` (Decision tables), `docs/codebase-summary.md` (entry step).

### 4. Tests

`tests/test_drawio_folder_project.py` (7 tests, all fail on the base):

- `tricc -i <folder>` path (`run_project_build` without precollected files) builds and calls `diazepam`;
  before: `XMLSyntaxError`.
- `tests/build.py -i <folder>` path (precollected `.drawio`/`.yaml`/`.yml` listing including
  `tricc.yaml`) builds; before: `XMLSyntaxError`.
- `build_jobs` gives `DrawioStrategy` only `dosing.drawio`.
- A YAML project with a top-level table listed in `decision_tables` gives `YamlStrategy` only the activity.
- A `.yaml` activity in a draw.io folder is skipped with a warning naming it and `DrawioStrategy`.
- Explicit `-i a.drawio,b.yaml`: each strategy keeps its own extension.

Existing projects with interventions (mixed draw.io + YAML) are covered by the existing tests, unchanged.

### 5. Acceptance criteria

- `tricc -i <folder>` and `tests/build.py -i <folder>` build a draw.io folder that holds `tricc.yaml`
  (no interventions) and `tables/*.yaml`; the tables are used.
- Builds with interventions give the same files as before.
- `python -m pytest tests/` green, `flake8` clean on the touched files.

---

## Open questions

None.

## Decisions

- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: a file the input strategy does not read is skipped with a warning rather than routed to
  another strategy by its extension: mixing strategies stays an explicit intervention `activity`
  mapping (narrowest change). (implementation)
