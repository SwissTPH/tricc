# Processing Pipeline

## 1) Input collection

`tests/build.py` and the `tricc` CLI parse inputs and load file content strings.

Google Drive file/folder URLs (CLI `-i`, or `segment:` in `tricc.yaml`) are
downloaded first, then read as local files.

## 2) XML parsing

`DrawioStrategy` calls `read_drawio` (`tricc_oo/parsers/xml.py`), which parses the full XML payload via `lxml`.

The parser expects draw.io XML (`<mxfile ...>`). Non-XML or HTML content fails early.

## 3) Page/activity creation

`create_activity` in `tricc_oo/converters/xml_to_tricc.py`:

- resolves root node (`start` or `activity_start`)
- creates activity object
- loads edges and nodes
- runs `process_edges` (interprets arrow labels: yes/no, factors, conditions)
- enriches nodes (hints/help/media)
- runs `propagate_activity_repeat` when `activity_start.repeat` is set
- assigns process/start-page metadata

## 4) Experimental page control

When root status is experimental, detailed activity processing is skipped/limited by design.

This allows draft pages to stay in the model without entering full downstream generation.

## 5) Graph linking

`DrawioStrategy.linking_nodes` wires page graph semantics:

- normal next/prev links
- `goto` traversal and activity instances (`instance > 0` / `0`), or snippet injection when
  `asGroup` is false (deprecated: `instance == -1`); `page` resolved onto the instance
- `link_out` to `link_in` resolution
- loop warnings and edge validation

Display text is read at **input load**, for display models only, into a ProseMirror
document (`TriccText`, `tricc_oo/text/`; a text without structure stays a plain `str`):
draw.io label HTML through the schema's parse rules, YAML labels and designation `value`s as
Markdown, editor documents from the `designation-doc` extension. `${field}` tokens become
`interp` nodes whose names `process_reference` resolves like any reference. Every output
renders the same document: Markdown for ODK/CHT, plain text plus Markdown or XHTML for FHIR,
a `CONCATENATE` for dynamic text. The schema, the canonical form and the shared fixtures
(`tests/text/fixtures/`, also run by the frontend) are in
`feature/20261120-prosemirror-display-text.md`; `${field}` authoring in
`feature/display-text-injection.md`.

**Project retrievals** (`feature/20261109-project-retrievals.md`): `load_libraries` reads each
library `define "#code"` and its `@retrieval.*` tags into `project.library_retrievals`
(`feature/20261201-logic-library-retrievals.md`). Once every page is loaded,
`attach_library_calculates` reads them with the retrieval dictionary
(`read_project_retrievals` in `tricc_oo/converters/retrieval.py`), collects the `"#name"` references of the loaded pages and
library calculates, and hangs one `TriccNodeRetrieval` (a populate node named `#name`, exported
as `r_<name>`) per used retrieval on the main page, like a library calculate. An unknown code is
an error. `Retrieve('name')` parses to the same reference; `Retrieve('weight', 'P3M'[, field])`
parses to an implied retrieval `#weight@P3M[.field]`, synthesised from the concept
(`implied_retrieval`, `feature/20261125-requires-and-implied-retrievals.md` §3); a quoted
`"#weight@P3M"` is refused when parsed (`E_RETRIEVAL_QUOTED_IMPLIED`).

**Prerequisites** (`requires`, same spec §1–§2): the runner loads the activities of the
interventions an intervention `requires` and collects the concepts they record (inputs,
persisted calculates); with an activity's own `requires` concepts, each one the intervention
references becomes a `context=encounter` populate node named by the concept
(`tricc_oo/converters/requires.py`), hung first on the start page, so it is the first version of
the concept and a redefinition in the form is a later version (`E_REQUIRES_UNKNOWN` for an
unknown intervention or concept).

## 6) Calculate load, versioning, and inheritance

Core walk in `tricc_oo/visitors/tricc.py` (`load_calculate` and related):

1. **`set_last_version_false`** — renumbers export-name peers so ODK field names stay unique
   (`_Vv_n`; `_Rr_n` only when `repeat > 1`). Peers with `repeat <= 1` (including `-1`) share one pool.
2. **`get_versions` / `version_filter`** — prior nodes for the same `(name, repeat)`.
3. **`get_version_inheritance`** — merges **all** prior versions into the current node’s
   expression / relevance / save calculate (advanced merge; see `feature/advanced-merge-calc.md`):
   - `GET_INHERITED_VALUE` for multi-version display/calculate values
   - datatype-aware `merge_expressions` (boolean OR, numeric coalesce/plus, …)
   - origin-signature grouping when calculate formulas differ
   - `repeat=-1` excluded as source and receiver of value inheritance
   - `populate` with `context=history` skips value inheritance
4. **Relevance / skip (three layers)** — see `fix/20260914-skip-display-not-path.md`:
   - Graph `node.relevance` is **arrival / flowchart only**. `load_calculate` does **not**
     NAND “already captured” onto it (that used to hide everything after a skipped widget).
   - Printed question/note `relevant` (XLSForm) and FHIR `enableWhen` NAND skip:
     arrival **and not** already captured in the **same author slot**. Calculate/bridge
     **rows** do not get this NAND. Helpers: `serialize_display_relevance`,
     `get_already_captured_expression` in `visitors/tricc.py`.
   - Path/bridge calculates (`TriccNodeDisplayBridge` / `TriccNodeBridge`, e.g. `pFPb…`)
     use arrival **or** already captured (`pass_skipped` on `get_node_expression`).
   - Same slot (omitted `repeat` = 1) suppresses re-asking; `repeat=2` does not.
     Cross-activity skip also requires the earlier activity was entered (`gcalc_…`).
5. **`process_reference` / `process_operation_reference`** — resolve refs; for value expressions,
   multi-version display models expand to `GET_INHERITED_VALUE` (newer-first). Relevance keeps a
   single last-version ref. `GET_REPEATED_VALUE` (authored as `GetRepeatedValue`) pins resolution
   to one capture slot, or to any slot (latest so far) when the slot argument is omitted.

## 7) Output strategy execution

After project graph creation, selected output strategy runs (`-O`).

Built-in output strategies (registered in `tricc_oo/strategies/__init__.py`):

| Strategy class | Purpose |
|----------------|---------|
| `XLSFormStrategy` | Standard ODK XLSForm |
| `XLSFormCDSSStrategy` | CDSS-oriented XLSForm variant |
| `XLSFormCHTStrategy` | Community Health Toolkit (CHT) XLSForm |
| `XLSFormCHTHFStrategy` | CHT + HF combined variant |
| `HTMLStrategy` | HTML form preview |
| `DHIS2Strategy` | DHIS2 program export |
| `OpenMRSStrategy` | OpenMRS form export |
| `FHIRStrategy` | FHIR SDC (Questionnaire, Library/CQL, StructureMap, ValueSet) |
| `OpenSRPStrategy` | FHIR-Core / OpenSRP bundle (extends `FHIRStrategy`) |

Each strategy turns a used retrieval into its own input through `retrieval_expression`
(the runner calls `check_retrievals` first, so an unsupported one fails before any output):

| Strategy | Retrieval export |
|----------|------------------|
| `FHIRStrategy`, `OpenSRPStrategy` | `define "#name"` in the Helper library (catalogue in `populate_helper.py`; `custom`: its `text/cql` expression); references read `Helper."#name"` |
| `XLSFormCHTStrategy`, `XLSFormCHTHFStrategy` | hidden calculate `r_<name>` reading `instance('contact-summary')/context/<name>` (`custom`: its `text/x-xlsform` expression); references become `${r_<name>}`; `<form>.contact-summary.json` lists the keys grouped by concept and window |
| `XLSFormStrategy`, `XLSFormCDSSStrategy` | `custom` only (`text/x-xlsform`); a function fails with the retrieval code and strategy name |
| others | fail with the retrieval code and strategy name |

Lookup by name: `get_output_strategy("XLSFormCHTHFStrategy")` or pass the class directly in tests.
List registered names: `list_output_strategies()` from `tricc_oo.strategies.registry`.

`GET_INHERITED_VALUE` serializes as **`coalesce(...)`** in XLSForm/CHT strategies.
`GET_REPEATED_VALUE` serializes its resolved concept operand only — an explicit repeat slot is a
resolution-time filter and never reaches the exported expression.

### Output walk contract

`BaseOutPutStrategy.execute()` runs four node walks, then writes and validates:

```text
process_base        → generate_base
process_relevance   → generate_relevance
process_calculate   → generate_calculate
process_export      → generate_export
export / validate
```

Each `generate_*` callback is invoked with `node`, `processed_nodes`, `stashed_nodes`, `process`, and `warn`. The walker keeps a mutable `process` list (default `["main"]`) and forwards it on every recursive step, including nested activity roots, groups, dangling calculates, options, and post-activity `next_nodes`. XLSForm relevance is still written during export (`generate_relevance` is a no-op there). FHIR/OpenSRP keep assembling CQL, StructureMaps, PlanDefinition, and Composition **after** these walks — those artifacts are not produced by the node walker.

See `feature/20260824-output-walk-context.md`.
