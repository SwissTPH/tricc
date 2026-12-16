# Codebase inventory (quality pass, 2026-12-02)

Per-module classification of `tricc_oo/` produced by the code-quality pass on branch
`refactor/code-quality`. Dead-code claims were checked by grep over `tricc_oo/`, `tests/`,
`scripts/`, `docs/`, `feature/` and `fix/`; name-dispatched methods (`tricc_operation_*`, ANTLR `visit*`)
are not dead. See [codebase-summary.md](codebase-summary.md) for the architecture overview.

## State after the pass

The per-file entries below describe the code **at the start of the pass** (line numbers refer to
it). What changed afterwards:

- Removed (commits `Refactor: :fire:`): `converters/xpath_to_cql.py` (raised `NameError` on
  import), `serializers/planuml.py`, `simple_and_join`,
  `XLSFormCDSSStrategy.add_tab_breaks_choice`, the duplicate `get_max_version` /
  `get_max_named_version`, and about 25 other unreferenced functions and methods; unused imports in
  11 modules; the `babel` dependency.
- Not removed but replaced (PR #130, `fix/20261202-simplify-operations.md`): `simplify_with_sympy`
  and its 4 helpers gave way to `tricc_oo/models/simplify.py`, which now runs on every export;
  `sympy` stays a dependency. The entries below that call it dead describe the old code.
- Corrections to the entries below, found while writing the summary: the module-level `models/`
  imports from `converters/` are two leaf helper modules (`converters/utils`, `converters/duration`);
  `models/` also imports `converters/cql_to_operation` and the FEEL cell parser, but inside
  functions, as do the other upward imports, so "layering inverted" is milder than written (exact
  list: summary §2); the four
  ANTLR error listeners are not duplicates (two collect, one raises, they return different shapes),
  so they were left alone; `converters/xlsform/g4` is kept (a grammar with no importer now);
  `DHIS2Strategy` was not registered (fixed by #117, which also removed the orphan Spice output), and the `"BaseOutPutStrategy"` name is
  registered to the helper `_wrapped` (`base_output_strategy.py:10`), not to the class; `remove_dots` / `chf_clean_name` in
  `visitors/xform_pd.py` are not dead (`chf_clean_name` is used by `get_tasksstrings`).
- Coverage after: **1984 passed, 146 skipped**; total 65% (34337 statements, 11872 missed);
  hand-written code 82% (81.6%: 20395 statements, 3750 missed), ANTLR parsers 42% (41.7%);
  re-run and confirmed by the coherence check. Packages after (statements / missed / cover): see the report table below.

| Package | Before | After |
| --- | ---: | ---: |
| GENERATED(antlr) | 41% (13942 st.) | 42% (13942 st.) |
| __init__.py | 100% (1 st.) | 100% (1 st.) |
| cli.py | 46% (46 st.) | 98% (46 st.) |
| runner.py | 73% (216 st.) | 73% (216 st.) |
| tricc_oo/converters | 82% (5165 st.) | 86% (4940 st.) |
| tricc_oo/data | 94% (84 st.) | 94% (84 st.) |
| tricc_oo/models | 79% (3000 st.) | 89% (2661 st.) |
| tricc_oo/parsers | 79% (73 st.) | 84% (67 st.) |
| tricc_oo/serializers | 81% (675 st.) | 84% (671 st.) |
| tricc_oo/strategies | 76% (7440 st.) | 77% (7416 st.) |
| tricc_oo/text | 94% (728 st.) | 94% (728 st.) |
| tricc_oo/tools | 83% (121 st.) | 83% (121 st.) |
| tricc_oo/visitors | 74% (3497 st.) | 77% (3444 st.) |

## Baseline (before the pass)

`pytest tests/ --cov=tricc_oo`: **1893 passed, 146 skipped**, total coverage **64%** (34988 statements,
12690 missed). The ANTLR-generated parsers (`converters/cql`, `converters/feel`, `converters/xlsform/g4`)
account for 13942 statements at 41%; excluding them the hand-written code is at 79%.

| Package | Statements | Missed | Cover |
| --- | ---: | ---: | ---: |
| GENERATED(antlr) | 13942 | 8172 | 41% |
| __init__.py | 1 | 0 | 100% |
| cli.py | 46 | 25 | 46% |
| runner.py | 216 | 58 | 73% |
| tricc_oo/converters | 5165 | 925 | 82% |
| tricc_oo/data | 84 | 5 | 94% |
| tricc_oo/models | 3000 | 635 | 79% |
| tricc_oo/parsers | 73 | 15 | 79% |
| tricc_oo/serializers | 675 | 129 | 81% |
| tricc_oo/strategies | 7440 | 1753 | 76% |
| tricc_oo/text | 728 | 41 | 94% |
| tricc_oo/tools | 121 | 21 | 83% |
| tricc_oo/visitors | 3497 | 911 | 74% |

Legend of the per-file entries: kind / pattern / responsibilities / dependencies / coverage / smells,
with `file:line` anchors against the code at the start of the pass.

---

# Part A. converters/, parsers/, tools/, data/
## Inventory: tricc_oo/converters (top level), parsers, tools, data

Method: AST scan of defs + `grep -rnw` over tricc_oo, tests, scripts, docs, feature/, fix/ (an AST/grep helper output lives in scratchpad/an.out). Coverage from /tmp/claude-1000/cov0.txt. `vulture --min-confidence 80` and `flake8 F401,F841` hits are listed per file and in the final section. Paths relative to repo root. Line numbers = def lines.

Cross-cutting smells
- Layering inversions: converters import upward into strategies/visitors (`project_config.py:217` -> strategies.registry; `retrieval.py:294,303` + `cql_library.py:598` -> strategies.input.param_build; `capabilities.py:376,423,457` -> visitors.expression_checks; `tricc_to_xls_form.py` -> converters.fhir.populate_helper; `drawio_params.py:34` -> xml_to_tricc) mostly via function-local imports to dodge cycles (cql_library.py 350/447/513/532/598, retrieval.py 237/294/303, capabilities.py 307-463, datadictionnary.py 79/95, decision_table.py 83/569).
- Every ANTLR `syntaxError(self, recognizer, offendingSymbol, ...)` override (cql_library:197, cql_to_operation:458, feel_cell:29, lang:111, xpath_to_cql:298) trips vulture/7-param; required by the ANTLR signature, so not removable. 4 near-identical error-listener classes = duplication (see refactor list).
- Deprecated pydantic v1 API: `CodeSystem.parse_obj` codesystem_to_ocl.py:113, `CodeSystemConcept.construct` datadictionnary.py:333, `.copy()` datadictionnary.py:269 (warnings in cov0.txt).

### call_binding.py (171 lines)
- kind: utility / domain helper. Pattern: pure functions + dataclass-like `CallParam`; sentinel `_Sentinel` (27).
- Does: positional/named argument binding and `$param` substitution for calls to library functions / tables (shared by decision tables and CQL library).
- Public: `CallParam`, `CallError`, `TriccParameterReference`, `substitute_parameters`, `is_named_arguments`, `split_named`, `bind_arguments`(132, 6 params).
- Inbound: cql_library, cql_to_operation, decision_table, visitors/calls.py, tests/test_calculate_functions. Outbound: models.base.
- Coverage 97% (missing 32, 91). No dead code found.

### capabilities.py (498)
- kind: validator + loader. Pattern: version-constraint resolver, JSON-schema-validated "capability statement", check-and-collect `CapabilityIssue` list.
- Does: load/resolve output capability statements (`tricc.yaml`), diff them, check a project's expressions/retrievals against them.
- Public: `TriccCapabilityError`, `ResolvedStatement`(162), `resolve_statement`, `load_project_statements`, `check_project`(411), `check_output_statements`, `report_issues`, `validate_statement`, `satisfies`.
- Inbound: runner.py, tests/test_capability_check, test_output_capabilities. Outbound: lang, retrieval, models.base, visitors.expression_checks (all but lang lazily).
- Coverage 88% (uncovered 279-286, 396-399, 445-447, 467-469 error branches).
- Smells: `diff_statements`(277) CONFIRMED DEAD (def only; no refs anywhere incl. tests/docs). `except Exception` at 467 (logged at debug, returns []: swallows retrieval errors). 5 function-local imports at 307-463.

### codesystem_to_ocl.py (183)
- kind: serializer/adapter (FHIR CodeSystem JSON -> OCL payload). Pattern: transform pipeline of small functions.
- Public: `transform_fhir_to_ocl`(94, **90 lines**, 4 params). Others private-ish.
- Inbound: ONLY tests (tests/to_ocl.py script, tests/test_block_calls.py:335). No production caller in tricc_oo (grep). Outbound: datadictionnary, models.ocl.
- Coverage 58% (20-33, 55-75 = `extract_properties_metadata`/`extract_concept_properties` untested; 83,125,169,179).
- Smells: orphan from the product pipeline (only a dev script uses it; docs mention it in feature/20261111-block-params...:831 as "skipped"); `extract_concept_properties`(49) nesting depth 10 (AST depth metric); deprecated `parse_obj` :113.

### cql_library.py (702)
- kind: parser + registry of library functions. Pattern: ANTLR parse -> `_ParsedLibrary` (232) -> signature objects; tag-comment mini-DSL (`@param`, `@retrieval.*`).
- Does: parse CQL logic libraries (functions, params, retrievals), merge with dictionary-declared functions, link calls to calculates.
- Public: `FunctionSignature`(155), `FunctionError`, `library_dialect`, `parse_cql_library`, `parse_cql_library_functions`, `parse_cql_library_retrievals`, `build_library_calculates`, `read_dictionary_functions`, `link_functions`, `native_function_type`, `function_signature`, `parse_param_tag`.
- Inbound: ~8 tests + strategies/input/base_input_strategy, param_build, others (grep). Outbound: call_binding, cql.* (generated), cql_to_operation, datadictionnary, lang, retrieval, utils, xml_to_tricc.
- Coverage 98%. Smells: 5 lazy imports (350,447,513,532,598); `_RaiseOnSyntaxError` (192) duplicates `CQLErrorListener`/`_Collect`/`_CollectErrors`; module imports both generated `cql.cqlParser` and `cql.tricc_cqlParser`. No dead functions found.

### cql_to_operation.py (509)
- kind: visitor/adapter (CQL parse tree -> TriccOperation AST). Pattern: ANTLR Visitor (`cqlToXlsFormVisitor`).
- Public: `transform_cql_to_operation`(464, 67 ext refs), `stored_data_functions`(53), `as_concept_reference`, `as_code_literal`, `CQLErrorListener`(450).
- Inbound: many tests + cql_library, xml_to_tricc etc. Outbound: call_binding, cql.* generated, lang, utils, models.base. Wraps generated `converters/cql/{cqlLexer,cqlParser,tricc_cqlVisitor}`.
- Coverage 78% (uncovered 159-168, 227-232, 262-267, 289-292, 383-392, 494-509).
- Smells: class `cqlToXlsFormVisitor`(109) is a **339-line god class** (name stale: it emits operations, not XLSForm); `transform_cql_lib_to_operations`(501) CONFIRMED DEAD (only a docstring mention at :113); vulture: unused `offendingSymbol` :458.

### datadictionnary.py (354)  (sic: spelling is the module name)
- kind: domain helper over FHIR CodeSystem/ValueSet (concept dictionary). Pattern: module-level function library over pydantic fhir.resources models.
- Public: `add_concept`, `find_concept`, `lookup_codesystems_code`, `concept_text`, `add_concept_texts`, `has_role`, `is_template_concept`, `init_codesystem`, `check_and_add_concept`(305, 50 lines), `split_concept_ref`, `concept_display_text`, `add_designation`.
- Inbound: ~15 (tests, codesystem_to_ocl, cql_library, retrieval, fhir/concept_mapper, fhir/ids, fhir/structuremap, xml_to_tricc, ...). Outbound: tricc_oo.text(.model), visitors.text_injection (upward).
- Coverage 95%. Smells: `init_valueset`(291) CONFIRMED DEAD (only a feature/test-spec-strategy.md:33 note saying "defined but never called"); deprecated `.copy()` :269 / `.construct` :333; lazy imports 79, 95.

### decision_table.py (578)
- kind: strategy/expander + validator. Pattern: call -> expansion (`TableCall` 123, binder callback `binder or bind_left_out_to_fallback`).
- Does: expand `table(...)`/zscore calls into AND/OR operation trees from decision-table models; static checks.
- Public: `expand_decision_tables`(176, 6 params), `contains_table_call`, `check_node_tables`, `check_project_tables`, `iter_activity_nodes`, `resolve_table`, `TableCall`.
- Inbound: serializers/dmn_instance, dmn_js, strategies/input/base_input_strategy, strategies/output/xls_form, visitors/calls, visitors/expression_checks, tools/drugs_js_to_tables(types), tests. Outbound: call_binding, retrieval, data.anthro (lazy :83), models.*.
- Coverage 98%. Smells: `_expand_zscore`(244) and `expand_call`(365) 7 params; helper `_and`(392), `_static`(383) tiny re-implementations of operation builders; `iter_activity_nodes` list-concat `pages + library_calculates` repeated in decision_table:561, calls.py:664, expression_checks:42 (3 copies of the same expression).

### drawio_params.py (408)
- kind: adapter/serializer (draw.io block-call XML <-> params model). Pattern: template/resolver pair (`drawio_template`, `drawio_render`, `drawio_resolver`).
- Public: `normalize_types`, `call_args`, `drawio_template`(142, 59), `drawio_add_calculate`, `drawio_calculates`, `drawio_render`(307, 59), `drawio_resolver`.
- Inbound: strategies/input/drawio.py, tests/test_block_calls. Outbound: xml_to_tricc (`clean_link`, `get_id`), models.params, parsers.xml (`type_name`).
- Coverage 93%. Smells: imports a converter (`xml_to_tricc`, 1756-line module) only for two tiny helpers; no dead found.

### drawio_type_map.py (387)
- kind: data table (static `TYPE_MAP` dict, line 39) mapping draw.io `odk_type` -> node classes. Importers: xml_to_tricc, 3 tests. Coverage 100%.
- Smells: unused import `TriccNodeTrigger` :21 (vulture 90% / flake8 F401). Note: `TriccNodeTrigger` not mapped, check intent.

### duration.py (84)
- kind: utility. `parse_duration`, `to_days`, `to_fhir_duration`, `coerce_optional_duration`. Inbound: models/project_config, strategies/output/opensrp, xlsform_cht, tests. Outbound: none. Coverage 78% (error branches 25-32, 48, 63, 73, 83). No smells.

### feel_cell.py (95)
- kind: parser wrapper over generated `converters/feel/{TriccFeelParser,tricc_feelLexer}`. Pattern: error-collecting listener `_Collect`(23). Public: `parse_cell_tree`, `cell_value`. Inbound: models/decision_table, tests/test_feel_cells. Coverage 98%. Smells: duplicate listener (see cross-cutting); vulture `offendingSymbol` :29.

### google_drive.py (274)
- kind: adapter (Google Drive API) / CLI-input helper. Pattern: URL classifiers + resolve-to-local-path.
- Public: `is_google_drive_url`, `extract_google_drive_file_id`, `list_google_drive_folder_files`(109, 60), `download_google_drive_file`(171, 62), `resolve_google_drive_source`(235). Inbound: project_config, tests/build.py, tests/test_google_drive.
- Coverage **41%** (111-168, 178-232 network/auth paths untested).
- Smells: `download_google_drive_file` param `original_url` :174 unused (vulture 100%); `except Exception` at 154, 166, 206, 230; nesting depth 5 in the two 60-line functions; `get_drive_service` (95) has 0 ext refs but used internally.

### image_media.py (171)
- kind: utility (embedded base64 image decode/resize). Public: `parse_embedded_image`, `maybe_resize_image`(100, 53), `write_image_file`, `effective_caps`, `object_image_caps`. Inbound: xml_to_tricc, tests/test_image_resize. Coverage 74% (34-44, 107-123, 135-151 error/Pillow branches).
- Smells: swallowed error `except Exception: pass` at :119-120 (EXIF transpose failure silent; the only bare-pass in scope); `parse_max_attr` partly untested.

### lang.py (147)
- kind: parser wrapper (CQL expression profile/dialect checking over generated tricc_cql*). Public: `lang_version`, `load_lang_json`, `error_code`, `CqlSyntaxError`, `parse_cql_expression`(120), `profile_construct`. Inbound: ~10 (tests, capabilities, cql_library, cql_to_operation, ...). Coverage 100%. Smells: vulture `offendingSymbol` :111; `_CollectErrors`(106) is a 4th error-listener copy.

### project_config.py (237)
- kind: loader/resolver (tricc.yaml discovery, segment globs, Drive sources, output dirs). Public: `find_project_root`, `load_project_config_file`, `load_project_config_for_input`, `resolve_segment_globs`(143), `resolve_output_dir`, `enforce_tricc_version`, `valid_exts_for_strategy`. Inbound: ~15 tests + runner/cli (grep). Outbound: google_drive, models.project_config, strategies.registry (lazy :217; upward). Coverage 79% (81-94 Drive-segment path, 25-29).
- Smells: name collides with `tricc_oo/models/project_config.py`; `except Exception` :114.

### retrieval.py (570)
- kind: domain model + loader (clinical data "retrievals" in code systems/libraries). Pattern: dataclass `Retrieval`(98) + readers/builders; error class `TriccRetrievalError`.
- Public: `Retrieval`, `read_retrieval`(158, 53), `read_retrieval_tags`(219, **71 lines**), `read_project_retrievals`, `build_used_retrievals`, `add_retrieval`, `iter_retrievals`, `custom_expression`, `unsupported`, `cql_quantity`, `period_days`, `is_retrieval_node`.
- Inbound: capabilities, cql_library, decision_table, fhir/populate_helper, base_input_strategy, tests. Outbound: datadictionnary, utils, models.*, strategies.input.param_build (lazy 294/303; upward).
- Coverage 94%. Smells: `read_project_retrievals` scans each library per call (see refactor); `fill_placeholders`(512), `used_retrieval_codes`(381) have no external refs (internal use only, not dead).

### tricc_to_xls_form.py (111)
- kind: utility (export-name generator; name is historical, not a converter anymore). Public: `get_export_name`(48, 155 ext refs), `get_list_names`(104, used visitors/tricc.py:63,4311). Inbound: visitors/tricc, fhir/*, serializers, many tests. Coverage 81% (105-111).
- Smells: `get_export_name` nesting depth 9 (54 lines, if-chain per node type); imports `fhir.populate_helper` (circular-prone); module name misleading.

### utils.py (123)
- kind: utility. `clean_name`, `generate_id`(68 ext), `get_rand_name`, `remove_html`, `remove_html_full`, `xpath_literal`, `quoted_literal`, `unquote_literal`, `clean_str`, `replace_all`. Inbound: ~25 modules. Coverage 96% (26,29,31). Smells: `replace_all`(13) only used by `clean_str`(19) which has 2 external refs; low-cohesion grab-bag; `remove_html`/`remove_html_full` near-duplicates (14 lines each).

### xml_to_tricc.py (1756)  -- largest file in scope
- kind: parser/builder (draw.io XML -> TRICC node graph). Pattern: procedural pipeline get_nodes -> enrich_node -> process_edges/process_edge_label -> groups/goto/repeat; per-edge-type `process_*_edge`.
- Public (importers): `get_nodes`(826, 60), `create_activity`, `create_root_node`, `process_edges`, `parse_expression`(1397), `load_expressions`(1235), `shield_required`, `clean_link`, `get_id`, `add_group`, `get_yes_no_options`, `read_start_as_group`, `TriccPageConflictError`, `TriccRhombusError`.
- Inbound: strategies/input/drawio.py, drawio_params, cql_library, ~12 tests. Outbound: cql_to_operation, datadictionnary, drawio_type_map, fhir.populate_helper (upward), image_media, utils, parsers.xml, visitors.text_injection (upward), models.*.
- Coverage 80% (195 missing lines; clusters 123-208, 626-636, 1141-1172, 1466-1487, 1703-1715).
- God functions: `get_activity_details`(398, **92**, depth 5), `process_edge_label`(697, 75, depth 8), `add_tricc_base_node`(1175, 58, **9 params**), `enrich_node`(1109, 51, 7 params, depth 6), `parse_expression`(1397, depth 8), `set_mandatory_attribute`(1449, 49), `get_nodes`(826, 60).
- Dead: `get_max_version`(1039) and `get_max_named_version`(1047) CONFIRMED DEAD here (no call anywhere; duplicate copies also dead at visitors/tricc.py:85, 702 -- only a comment at visitors/tricc.py:1685 and a docs table mention); `enrich_node` param `help_before`(1109) unused (vulture 100%; only caller :592 never passes it).
- Unused imports: `os` :4, `TriccNodeActivity`/`TriccNodeMoreInfo` :38, `inject_node_before` :77 (flake8 F401, vulture).
- Smells: `except Exception` :1590 (logs+returns None, ok); `get_edges`/`get_message`/`get_image` call `get_elm(diagram,id)` per edge -> repeated XPath scans over whole diagram per node (O(nodes x diagram), see refactor).

### xpath_to_cql.py (338)
- kind: visitor (XLSForm XPath -> CQL), Pattern: ANTLR visitor `XPathToCqlVisitor`(99, 191 lines) over generated `converters/xlsform/g4/xlsform*` (the only user of that grammar).
- Public: `transform_xpath_to_cql`(303). **Inbound: none** (grep across tricc_oo, tests, scripts, docs; the string "xpath_to_cql" appears only in comments/docs prose: cql_library.py:101,316; fhir_form.py:195; fix/20261117-...:39,78).
- Coverage **0%** (181/181). vulture: `child_rule` :130 unused, `offendingSymbol` :298.
- CONFIRMED DEAD module (no import, no registry/string lookup, no test). Also makes `xlsform/g4` generated parser dead.

### parsers/xml.py (138)
- kind: parser helper (draw.io mxfile XML accessors). Pattern: stateless XPath helpers. Public: `read_drawio`, `get_tricc_type`, `get_tricc_type_list`, `get_mxcell_parent_list`, `get_elm`, `get_mxcell`, `get_edges_list`, `type_name`. Inbound: xml_to_tricc, drawio_params, strategies/input/drawio, tests/test_block_calls. Coverage 79% (53-56, 101-106, 135-138).
- Dead: `get_container_media`(25) and `get_select_option_image`(133) CONFIRMED DEAD (def only, no refs anywhere). `get_child_through_mxcell`(77) only used internally by `get_mxcell_parent_list`. Name `xml.py` shadows stdlib `xml` only for relative-import readers (absolute imports fine).

### tools/drugs_js_to_tables.py (192)
- kind: CLI/migration tool (`python -m tricc_oo.tools.drugs_js_to_tables drugs.js tables/`; CHT drugs.js -> decision-table YAML). Pattern: tiny JS-literal scanner + converter. Public: `read_drugs_js`, `drug_tables`, `write_tables`, `main`(176). Inbound: tests/test_decision_tables only; docs. Outbound: models.decision_table. Coverage 83% (177-188 `main` CLI untested).
- Data in dir: `tools/shapes.drawio` (41 KB) and `tools/TRICCS-Scratchpad.xml` (47 KB) are draw.io templates; NOT in `[tool.setuptools.package-data]` (pyproject.toml:50-54), so not shipped in the wheel; referenced only from docs/feature md (docs/index.md, docs/tricc-elements.md, feature/careplan.md, concept-repeat.md). `tools/__init__.py` is a 1-line docstring.
- Smells: hand-rolled JS parser (`_strip_comments` 42, `_array_literal` 71 depth 6) -- fragile but tested.

### data/ (package data)
- `data/anthro/` : `registry.py` (124; `builtin_decision_table`, `get_choice_rows`, `is_supported_table`, `get_supported_tables`, `normalize_table_id`), `ranges.py` (84; `points_to_ranges` 61 lines, `merge_sex_ranges`), `wfa.json` (12.5 KB WHO weight-for-age points) and the other WHO growth tables (`wfl`, `wfh`, `lhfa`, `bfa`, `hcfa`, `acfa`, `tsfa`, `ssfa`; `SOURCES.md`). Pattern: lazy JSON-backed registry producing `models.decision_table` objects; the ids, aliases, columns and what `x` reads come from `tricc_oo/lang/tables.json` (via `converters/lang_data.py`), the rows from the data files. Inbound: converters/decision_table (lazy), project_config, strategies/input/yaml.py, tests. Coverage registry 96% (31, 64), ranges 89% (31, 48, 51). `get_supported_tables` is exported (`__init__`) but referenced only there (public API, not dead strictly, zero callers).
- `converters/lang_data.py`: plain readers of the lang package (no ANTLR import): `load_lang_json`, the catalogue's table functions / built-in aliases, `tables.json`, and `render_message` for `errors.json` `messages`. `models/decision_table.py` (`TABLE_FUNCTIONS`, `BUILTIN_ALIASES`) and `converters/decision_table.py` (table messages) read it.
- `lang/statement.schema.json` (4 KB): JSON schema loaded by `capabilities._schema`(111). Shipped with `tricc_oo/lang/` (package-data) and in `@tricc/lang`.
- `converters/MC_README.md` (90 lines): stray doc on Medal Creator payload; referenced nowhere (grep) -- orphan doc in a code dir. Other converters/ subdirs (cql, feel, xlsform/g4, fhir) generated/out of scope.

#### Vulture / flake8 hits (scope converters, parsers, tools)
- Unused imports: drawio_type_map.py:21 TriccNodeTrigger; xml_to_tricc.py:4 `os`, :38 TriccNodeActivity + TriccNodeMoreInfo, :77 inject_node_before.
- Unused vars/params: google_drive.py:174 `original_url`; xml_to_tricc.py:1109 `help_before`; xpath_to_cql.py:130 `child_rule`; `offendingSymbol` (ANTLR API, keep) at cql_library:197, cql_to_operation:458, feel_cell:29, lang:111, xpath_to_cql:298.
- flake8 F841: none in scope.

#### Confirmed dead code / removal candidates
1. tricc_oo/converters/xpath_to_cql.py (whole file, 338 lines, 0% cov, no importers anywhere); then converters/xlsform/g4/* has no consumer.
2. tricc_oo/converters/capabilities.py:277 `diff_statements` (no refs anywhere).
3. tricc_oo/converters/cql_to_operation.py:501 `transform_cql_lib_to_operations` (docstring mention at :113 only).
4. tricc_oo/converters/datadictionnary.py:291 `init_valueset` (only a spec note that says it is never called).
5. tricc_oo/converters/xml_to_tricc.py:1039 `get_max_version`, :1047 `get_max_named_version`; duplicates at tricc_oo/visitors/tricc.py:85, 702 also dead (out of my scope, mention for the visitors owner).
6. tricc_oo/parsers/xml.py:25 `get_container_media`, :133 `get_select_option_image`.
7. Unused imports (list above); unused params `original_url` (google_drive.py:174, check callers pass it: it is optional and unused in body) and `help_before` (xml_to_tricc.py:1109).
8. Test-only (not dead but no production caller): tricc_oo/converters/codesystem_to_ocl.py (whole module; tests/to_ocl.py, tests/test_block_calls.py:335); `data/anthro.get_supported_tables`.
9. tricc_oo/converters/MC_README.md orphan doc; tools/shapes.drawio and TRICCS-Scratchpad.xml are unshipped templates (keep, but move to docs/ or package them).

#### Refactor candidates (ranked by value)
1. Split xml_to_tricc.py (1756 lines): extract edge processing (`process_edges`, `process_edge_label` 75 lines depth 8, `process_*_edge`), group/goto/repeat handling (146-400), and expression loading (`load_expressions`, `parse_expression`, rhombus/required helpers 1235-1450) into separate modules; reduce `get_activity_details` (92), `add_tricc_base_node` (9 params -> context object), `enrich_node`.
2. Break `cqlToXlsFormVisitor` (cql_to_operation.py:109, 339 lines) into per-construct handler tables and rename (it emits operations); add tests for the uncovered ranges (22% missing).
3. Delete dead code in the list above (xpath_to_cql + xlsform g4 grammar, 6 functions, 5 unused imports, 2 unused params); trivial, risk-free.
4. Unify the four ANTLR error listeners (cql_library:192, cql_to_operation:450, feel_cell:23, lang:106) in one `RaiseOnSyntaxError`/collector in lang.py.
5. Fix layering: converters importing strategies/visitors/fhir (list under cross-cutting); move `role_code_system_key`/`calculate_code_system_key` out of strategies.input.param_build and `iter_activity_nodes`/`project_nodes` to one neutral module, eliminating ~15 function-local imports.
6. Performance: `get_elm`/`get_message`/`get_image` in xml_to_tricc do per-id XPath scans over the whole diagram for every edge/node; build an id->element index once per diagram (parsers/xml.py). `read_project_retrievals`/`iter_activity_nodes` re-walk all pages repeatedly (3 call sites rebuild the same node list).
7. `get_export_name` (tricc_to_xls_form.py:48, depth 9): replace the type if-chain with a dispatch table; rename the module (not XLSForm-specific).
8. google_drive.py at 41% coverage: mock the Drive service and cover list/download/resolve; replace broad `except Exception` (154,166,206,230); drop `original_url`.
9. Replace deprecated pydantic v1 calls (`parse_obj`, `construct`, `.copy`) with `model_validate`/`model_construct`/`model_copy`.
10. Decide fate of codesystem_to_ocl.py (58% cov, test-only): wire into CLI or move to tests/tools.

---

# Part B. FHIR / CQL (converters/fhir, fhir_form, opensrp)
## FHIR / OpenSRP / CQL-retrieval inventory
Paths relative to repo root. Coverage from /tmp/claude-1000/cov0.txt. Dead-code claims grep-checked over tricc_oo, tests, scripts, docs, feature/, fix/ (excl. .venv). `tricc_operation_*` methods are dispatched by name (`getattr(self, f"tricc_operation_{op}")`, fhir_form.py:473-474, 3216-3222) so they are NOT dead by plain grep; vulture's 60% hits on them are false positives.

### tricc_oo/converters/fhir/ (package, `__init__.py` empty)
Pattern: flat helper modules (pure functions), consumed by FHIRStrategy/OpenSRPStrategy; no classes except `ExtractionRule` (dataclass-like).

### fhir/concept_mapper.py (309 L, 93%; miss 93,109,208,252,294-308)
- Kind: utility/mapping (concept type -> FHIR resource/value field). Public: get_fhir_resource:71, get_fhir_value_field:99, infer_concept_type:181, resolve_concept_type:222, diagnosis_concept_code:236, get_qr_value_field:249, classify_extraction:256.
- In: structuremap.py, populate_helper.py, fhir_form.py, visitors/calls.py, 2 tests. Out: converters.datadictionnary, models.base/calculate/tricc.
- Smell: get_fhir_value_field:99 has no production caller (tests only: tests/test_strategies/test_opensrp_strategy.py:292-300).

### fhir/cql_value.py (181 L, 91%; miss 55,68,115,119)
- Kind: utility (CQL string builders: wrap_cql_for_item_type:88, is_observation_value_accessor:71, cql_helper_value_block:129). In: populate_helper, fhir_form, 4 tests. Out: none. Clean.

### fhir/fsh_serializer.py (393 L, 65%; miss 46-92,101-168,202-211 ...)
- Kind: serializer (FHIR JSON dict -> FSH text); dispatch table `_SERIALIZERS` by resourceType. Public: resource_to_fsh:20.
- In: tests/test_strategies/test_opensrp_strategy.py ONLY. No tricc_oo import (fhir_form.py:10 docstring and opensrp.py:14,118,214 say "no FSH dual-write").
- Smell: whole module production-dead (test-only, 393 L). `_fsh_header`:44 confirmed dead (0 refs). `except Exception` fallback at :35 (logged, pragma no cover).

### fhir/ids.py (135 L, 80%; miss 47-57,76,90,104,134)
- Kind: utility (id normalisation: to_fhir_id:32, fhir_resource_id:61, is_valid_fhir_id:80, is_uuid_id:94, readable_resource_filename:108). In: opensrp.py, fhir_form.py, structuremap.py, test. Out: none.
- Smell: is_uuid_id:94 test-only (test_opensrp_strategy.py:37,454-459).

### fhir/populate_helper.py (545 L, 91%; miss 58,83-95,116-117,164,212,259-263,284,293,319,327-330,533)
- Kind: adapter/builder (TriccNodePopulate -> FHIR target + CQL retrieval/populate CQL blocks). Public: normalize_populate_node:63, populate_participates_in_skip:100, populate_fhir_target:125, resolve_populate_reference:229, populate_fhir_item_type:296, populate_uses_inputs_group:333, get_cht_contact_summary_expression:343, cql_helper_populate_block:351, retrieval_cql_expression:459, retrieval_cql_defines:536.
- In (wide, incl. non-FHIR): tricc_to_xls_form, xml_to_tricc, input/yaml, visitors/tricc, xlsform_cht, serializers/xls_form, test_spec, fhir_form. Out: concept_mapper, cql_value, converters.retrieval, tricc_to_xls_form (lazy, cyclic-ish: tricc_to_xls_form imports populate_helper at :4).
- Smell: `get_cht_contact_summary_expression`:343 only tests+docs (tests/test_populate_context.py:8,108). Layering: a "fhir" helper used by XLSForm/CHT/xml/yaml inputs -> belongs outside fhir/. Mutual import with tricc_to_xls_form and retrieval.
- Smell: `retrieval_cql_expression`:459 (~77 L) builds CQL by strings.

### fhir/questionnaire_item_mapper.py (766 L, 85%; miss 145-748, 748-766 block)
- Kind: mapper/builder (node -> Questionnaire item type/extension dicts). Public: ~29 funcs; get_display_type_extensions:726 (nesting 6), build_initial_expression_cql:679 (confirmed dead).
- In: opensrp.py, fhir_form.py, structuremap.py, ~12 tests. Out: models.base only.
- Smell: unused constants FHIR_TYPE_DATETIME:27, OPENSRP_EXT_POPULATE:56 (0 refs). build_initial_expression_cql:679 imported at fhir_form.py:96 (unused, flake8 F401) and nowhere else. 748-766 untested.

### fhir/related_person.py (176 L, 95%; miss 59,63)
- Kind: builder (RelatedPerson resource). Public: patient_url_identifier:68, relationship_coding:105, build_related_person:126, structure_map_related_person_hints:165. In: opensrp.py, tests. F401 `Union` :12.
- Smell: build_related_person:126 test-only (test_opensrp_strategy.py:832; feature/opensrp-register.md:141).

### fhir/repeat_helper.py (349 L, 96%; miss 29)
- Kind: builder (repeat extension, FML rule, CQL repeat helper block). In: structuremap, fhir_form, many tests. Out: models.base.
- Dead: build_observation_repeat_extension:27 (0 refs anywhere). fml_repeat_extension_rule:63 test-only (tests/test_fhir_repeat.py:84-86; docs mention it as former FHIRStrategy usage). F401 `Union` :10; unused param `fhir_version` in cql_helper_repeat_block:93 (vulture 100%).

### fhir/structuremap.py (763 L, 96%; miss 97,138,140,223,247,260,283-295,421,425,562)
- Kind: builder/serializer (ExtractionRule model -> FHIR Mapping Language text). Public: ExtractionRule:57, merge_extraction_rules:201, build_extraction_rule:263, build_procedure_extraction_rule:336, build_extraction_fml:599.
- In: opensrp.py, fhir_form.py, 6 tests. Out: concept_mapper, ids, questionnaire_item_mapper, repeat_helper, tricc_to_xls_form.get_export_name, datadictionnary, models.base.
- Smell: dedupe_extraction_rules:245 confirmed dead (0 refs). Swallowed error `except Exception:` at :283 (falls back to node.name; get_export_name failure hidden). Dup: `_is_yesno_boolean_select`:112 duplicates FHIRStrategy._is_yesno_boolean_select (fhir_form.py:568); `_expression_is_boolean/_operation_is_boolean`:83/93 parallel to fhir_form `_operation_returns_boolean`:3904 family.

### fhir/text_format.py (79 L, 96%; miss 72)
- Kind: utility (rendering extension / plain text). In: opensrp, fhir_form, 1 test. Out: visitors.text_injection. Clean.

### tricc_oo/strategies/output/fhir_form.py (4939 L, 85%, 395 missed lines)
- Kind: strategy (BaseOutPutStrategy subclass, visitor-per-phase: generate_base/relevance/calculate/export + process_*), registered in strategies/registry. Dispatch pattern: reflective `tricc_operation_<op>` (CQL), `tricc_operation_fhirpath_<op>` (FHIRPath). Module funcs: format_fhirpath_decimal:~230, `_cql_type`:4935 (single class FHIRStrategy:335-4918, ~4580 lines, 305 methods = god class).
- In: opensrp.py, strategies/__init__.py, ~25 tests. Out: ~22 tricc_oo modules (models, visitors, 9 fhir/* helpers, retrieval, cql_library, tricc_to_xls_form, xml_to_tricc).
- Method clusters (line ranges):
  - Setup/entry: __init__ 358-441 (84 L), execute 502-553, resolve_form_id 481.
  - Media/image helpers 558-668; generate_base 670-886 (217 L, god function); item text/help/hint 888-1065; process_base/sort 1067-1099.
  - Section/group flattening and activity gating 1105-1365 (_flatten_items 1168-1289, 122 L).
  - Display text/relevance 1391-1550 (generate_relevance 1497-1550), activity-done items/relevance composition 1553-1882 (_add_activity_done_items 1644-1707, 64 L), inlined relevance, option toggles 1884-2044.
  - Calculate/CQL define 2047-2299 (generate_calculate 2075-2189, 115 L).
  - Export/post-processing 2301-2822: generate_export 2301-2359, ~25 prune/sanitise/hide helpers 2380-2763 (see below), export 2765-2822.
  - CQL library assembly 2858-3143 (_assemble_cql_libraries 2967-3023, _make_library_resource 3079-3143).
  - Operand/expression translation (CQL) 2825-3260, 3268-3340, 3345-4190 (type inference _is_*_reference 3769-3836, choice rewrite 3854-3896, number/boolean typing 3450-3635); `tricc_operation_*` CQL handlers 3295-4230.
  - FHIRPath handlers `tricc_operation_fhirpath_*` + iif/inherited-value helpers 4229-4816 (get_inherited_value 4480-4539, 60 L).
  - validate 4825-4865 + helpers 4868-4918.
- Deep nesting: get_tricc_operation_operand:2825 and get_tricc_operation_operand_fhirpath:3229 (depth 9 each), _fhirpath_has_top_level_operator:4657 (6).
- Untyped: 153 of 305 methods lack return annotation (set typing not done); 7 ctor args max 6 (no long param lists).
- Swallowed/over-broad `except Exception` (no re-raise): 1027, 1321, 1378, 1494, 1790, 1869, 2177, 2283 (`pass`, get_process), 2321, 3782, 3787, 3803, 3808, 3828, 3833, 4428, 4435. Several are `getattr`-style probes (3782-3833 `_is_*_reference`), but hide real bugs.
- Quadratic: `_find_item_by_link_id`:2047 (recursive linear scan) called per node/rule over every questionnaire at 768, 1539, 1672, 1736, 2011, 2102, 2152, 2165, 2297, 2330 (via _find_item_anywhere:3637), 2398 -> O(nodes x items). A path index already exists (`_ensure_item_path_index`:3369, `_item_path_for_link_id`:3393) but is not used for these. `_collect_all_link_ids`:2515 recomputed at 1176, 2677.
- Unused imports (flake8 F401): base64 :19 and :2972, Path :27, build_initial_expression_cql :80, TriccNodeDisplayModel :137.
- Dead methods: `_questionnaire_item_text`:921 (only fix/*.md mention), `_choice_codes_expr`:3891 (0 refs), `tricc_operation_add_or`:4232 (operator ADD_OR value is "and_or", models/base.py:447, so name-dispatch looks for tricc_operation_and_or which does not exist; handler unreachable; ADD_OR itself silently unsupported in FHIR). Alias handlers 4229 `tricc_operation_fhirpath_get_repeated_value` etc. are live.
- Duplication: 1:1 pairs of `tricc_operation_X` / `tricc_operation_fhirpath_X` (about 45 pairs, 3295-4230 vs 4229-4816) with similar structure; `_is_yesno_boolean_select`:568 duplicated in structuremap.py:112.

### tricc_oo/strategies/output/opensrp.py (1529 L, 84%; miss 237-305,372-408,727-752,1180-1213,1392-1441,1461-1489)
- Kind: strategy (OpenSRPStrategy(FHIRStrategy):110-1512, 36 methods) plus module fn `_xml_escape`:1515. Template-method override of export/validate.
- In: strategies/__init__.py, 5 tests. Out: fhir_form, 6 fhir/* helpers, ids, retrieval/visitors.
- Method clusters: export 170-227 (58 L); validate 229-316 (85 L, nesting 4, 237-305 mostly uncovered; Questionnaire emptiness 318-348); link_follow_up 626-720 (83 L) & _rewrite_follow_up_artifacts 722-752 (727-752 uncovered); generate_intervention_plandefinition 494-624 (131 L); generate_task_structuremap 754-956 (203 L, biggest); generate_composition 958-1094 (136 L); extension wiring 1097-1159; package cleaning 1161-1243 (OSError handlers 1184-1213 log only); push-script/template copy 1245-1410 (_copy_push_scripts 1273-1332); app-id stamping & questionnaire-field fixups 1412-1512.
- Templates: tricc_oo/strategies/output/templates/opensrp/ (1.1 MB): CompileStructureMap.java, compile-structuremap.sh, push-to-fhir.sh, env.fhir.example, Postman collection+environment, copied by `_copy_push_scripts` (opensrp.py:1294).
- Smell: `cohort_fup_fhir_output/` sample project (sym/tricc codesystems, questionnaires, structure maps, libraries) under templates/opensrp has NO reference in any .py file (grep for cohort_fup in tricc_oo/*.py: 0 hits; only fix/*.md mention); shipped in package as stale sample output (candidate to drop or move to examples/).
- Long functions >100 L: generate_task_structuremap:754 (203), generate_composition:958 (136), generate_intervention_plandefinition:494 (131).

### tricc_oo/converters/cql_library.py (702 L, 98%; miss 144,327,365,451,538,560,580,584)
- Kind: parser (ANTLR cql -> FunctionSignature/retrieval tags/calculate nodes) + registry (function signatures). Classes: FunctionError:150, FunctionSignature:155, _RaiseOnSyntaxError:192, _ParsedLibrary:232 (ANTLR listener/visitor). Public: library_dialect:201, parse_cql_library:469, parse_cql_library_functions:455, parse_cql_library_retrievals:493, build_library_calculates:530, read_dictionary_functions:588, link_functions:660, parse_param_tag:338, function_signature:324.
- In: retrieval.py, visitors/calls, expression_checks, input/base_input_strategy, param_build, models/tricc, fhir_form, 7 tests. Out: call_binding, cql/ ANTLR, lang, retrieval (lazy), cql_to_operation (lazy), xml_to_tricc.parse_expression (lazy), param_build (lazy), models.
- Smell: circular import with retrieval.py (resolved by lazy imports). _dictionary_param:563 nesting 6. parse_cql_library_functions:455 and parse_cql_library_retrievals:493 are thin projections of parse_cql_library:469 (callers: base_input_strategy.py:217; test only for the latter, tests/test_logic_library_retrievals.py:123) -> parse_cql_library_retrievals test-only. syntaxError(…7 args) at :197 is ANTLR signature (not a real smell). Misc: FunctionSignature.external:165/sources:174/retrieve:176 properties unused (vulture 60%; grep to confirm before removing).

### tricc_oo/converters/cql_to_operation.py (509 L, 78%; miss 98-99,138-168,199-232,262-292,323-356,383-410,454-461,494-509)
- Kind: parser/visitor (ANTLR tricc_cqlVisitor -> TriccOperation tree). Class cqlToXlsFormVisitor:109-447 (~40 visit methods), CQLErrorListener:450. Public: transform_cql_to_operation:464, stored_data_functions:53, as_concept_reference:80, as_code_literal:102.
- In: xml_to_tricc, cql_library, visitors/constant_eval, visitors/tricc, xlsform_cht, models/project_config, models/params, ~12 tests. Out: call_binding, cql/ ANTLR, lang, utils, models.base.
- Dead: transform_cql_lib_to_operations:501 (only a docstring mention at :113; no caller). Unused constants EXPRESSION:26, STRING:27, NUMBER:28 (0 refs; ANY:29 used?); STORED_DATA_FUNCTIONS_FILE:49 is test-only (tests/test_block_calls.py:58). 51 of 53 functions lack return annotations (visit methods). Coverage gaps: many visit methods untested (case, tuple, quantity, cast, polarity, retrieve).
- Smell: class named `cqlToXlsFormVisitor` (legacy name; emits TriccOperation, not XLSForm).

### tricc_oo/converters/retrieval.py (570 L, 94%; miss 155,172,175,188,195-196,241,245,260,268-269,371,471,488,522-523)
- Kind: domain model + parser/adapter. `Retrieval` pydantic model:98, TriccRetrievalError:94. Public: read_retrieval:158, read_retrieval_tags:219, read_project_retrievals:313, retrieval_refs:360, used_retrieval_codes:381, build_retrieval_node:411, build_used_retrievals:430, add_retrieval:456, cql_quantity:492, period_days:505, fill_placeholders:512, custom_expression:531, unsupported:553, is_retrieval_node:561, iter_retrievals:568.
- In: decision_table, capabilities, cql_library, fhir/populate_helper, visitors/calls, base_output_strategy, fhir_form, base_input_strategy, models/tricc, xls_form, xlsform_cdss, models/calculate, 3 tests. Out: datadictionnary, utils, models.base/calculate, param_build (lazy), cql_library (via cql_library import of this module; cyclic).
- Smell: Retrieval used by both FHIR (populate_helper) and XLSForm (xlsform_cdss) so it lives in converters/ correctly. Cyclic import with cql_library (lazy imports). No long functions (>60 L). model_config:101 flagged by vulture (pydantic config, false positive).

#### Confirmed dead code / removal candidates
- tricc_oo/converters/fhir/repeat_helper.py:27 build_observation_repeat_extension (0 refs anywhere)
- tricc_oo/converters/fhir/structuremap.py:245 dedupe_extraction_rules (0 refs anywhere)
- tricc_oo/converters/fhir/fsh_serializer.py:44 _fsh_header (0 refs); whole module (393 L) test-only, no tricc_oo importer
- tricc_oo/converters/fhir/questionnaire_item_mapper.py:679 build_initial_expression_cql (only an unused import at fhir_form.py:96/F401); consts :27 FHIR_TYPE_DATETIME, :56 OPENSRP_EXT_POPULATE (0 refs)
- tricc_oo/strategies/output/fhir_form.py:921 _questionnaire_item_text (docs mention only); :3891 _choice_codes_expr (0 refs); :4232 tricc_operation_add_or (unreachable: operator string is "and_or", models/base.py:447)
- tricc_oo/converters/cql_to_operation.py:501 transform_cql_lib_to_operations (docstring mention only); consts :26 EXPRESSION, :27 STRING, :28 NUMBER (0 refs; verify STRING/NUMBER via grep -w before removal)
- Unused imports: fhir_form.py:19,2972 base64; :27 Path; :80 build_initial_expression_cql; :137 TriccNodeDisplayModel; related_person.py:12 Union; repeat_helper.py:10 Union. Unused param fhir_version repeat_helper.py:93.
- Test-only (not dead if tests are kept): concept_mapper.py:99 get_fhir_value_field; ids.py:94 is_uuid_id; related_person.py:126 build_related_person; repeat_helper.py:63 fml_repeat_extension_rule; populate_helper.py:343 get_cht_contact_summary_expression; cql_library.py:493 parse_cql_library_retrievals; cql_to_operation.py:49 STORED_DATA_FUNCTIONS_FILE; fsh_serializer.resource_to_fsh:20.
- Probably unreferenced asset: templates/opensrp/cohort_fup_fhir_output/ (no .py reference; 1.1 MB templates dir total).

#### Refactor candidates (ranked by value)
1. Split FHIRStrategy (4580 L, 305 methods) into collaborators: ExpressionTranslator (CQL + FHIRPath `tricc_operation_*`, lines ~2825-4816, ~60% of file), QuestionnairePostProcessor (prune/sanitise 2380-2763), CqlLibraryAssembler (2858-3143), ActivityGating (1105-1882). Keeps the dispatch table explicit.
2. Collapse 45 paired `tricc_operation_X` / `tricc_operation_fhirpath_X` handlers into table-driven specs; fix/remove ADD_OR name mismatch (fhir_form.py:4232).
3. Break up god functions: generate_task_structuremap (opensrp.py:754, 203 L), generate_base (fhir_form.py:670, 217 L), generate_composition (opensrp.py:958), generate_intervention_plandefinition (opensrp.py:494), generate_calculate (fhir_form.py:2075), _flatten_items (1168); flatten nesting 9 in get_tricc_operation_operand(:2825/:3229).
4. Replace repeated recursive `_find_item_by_link_id` scans with a per-questionnaire link-id index built once (reuse `_ensure_item_path_index` at 3369).
5. Replace 17 broad `except Exception` in fhir_form.py (+ structuremap.py:283) with specific exceptions or logged fallbacks; the pass at fhir_form.py:2283 hides get_process failures.
6. Remove dead code/imports listed above; decide on fsh_serializer (delete module and its tests, or wire it in) and the stale templates/opensrp/cohort_fup_fhir_output sample.
7. De-layer: move populate_helper.py / retrieval CQL helpers out of converters/fhir (used by xlsform, yaml, xml inputs) and break cyclic imports retrieval <-> cql_library <-> populate_helper <-> tricc_to_xls_form.
8. De-duplicate `_is_yesno_boolean_select` (structuremap.py:112 vs fhir_form.py:568) and the boolean-expression helpers.
9. Add return types (153 methods in fhir_form.py; 51 in cql_to_operation.py) and rename cqlToXlsFormVisitor.
10. Cover gaps: fsh_serializer 65% (moot if deleted), cql_to_operation 78% (visit methods), opensrp.validate 237-305.

---

# Part C. strategies/ and serializers/
## Inventory: tricc_oo/strategies (minus fhir_form/opensrp) + tricc_oo/serializers

Paths relative to the repo root. Coverage from /tmp/claude-1000/cov0.txt.

### Mechanisms (context)
- **Registry** (`strategies/registry.py`): three module-level dicts `INPUT_STRATEGIES`, `OUTPUT_STRATEGIES`, `TEST_STRATEGIES` (registry.py:30-37) filled by decorators `@register_{input,output,test}_strategy("Name")`, which also `setdefault(cls.__name__)`. `get_*_strategy` accepts a name or a class (passthrough). Registration happens as an import side effect; `strategies/__init__.py:21-40` eagerly imports the built-ins. Nothing is discovered dynamically. Only `runner.py:46,346` plus tests call the getters.
- **Output chain**: `BaseOutPutStrategy(abc.ABC)` (base_output_strategy.py:47), a template method `execute()` (:92) driving process_base -> relevance -> calculate -> export -> validate. Then `XLSFormStrategy` (xls_form.py:104), `XLSFormCDSSStrategy` (xlsform_cdss.py:42), `XLSFormCHTStrategy` (xlsform_cht.py:54), `XLSFormCHTHFStrategy` (xlsform_cht_hf.py:17). The other branches: `HTMLStrategy`, `OpenMRSStrategy`, `DHIS2Strategy` (each directly on Base); `FHIRStrategy` -> `OpenSRPStrategy` (other agent). Expression dispatch is `getattr(self, f"tricc_operation_{op}")` (xls_form.py:546, openmrs_form.py:126, html_form.py:56), so the many `tricc_operation_*` methods have no direct callers and are not dead.
- **Input contract** (`BaseInputStrategy`, base_input_strategy.py:24): `file_extensions` class attribute, `__init__(input_path)`, abstract `execute(in_filepath, media_path)` (:127, declared without `self`), and a building-block protocol `new_project / load(file_content, media_path, project) / finalize(project, media_path) / link_project / process_pages / linking_nodes`. `execute == new_project + load + finalize`, so mixed Drawio+Yaml projects can feed one `TriccIntervention`. The base also holds `load_terminology/libraries/decision_tables/write_terminology/attach_library_calculates`, which are not input-specific (see refactors).
- **Test strategy** (third kind): `BaseTestStrategy` (strategies/test/base_test_strategy.py:42) runs after an output strategy. `TestSpecStrategy` is the only implementation.
- **xls_form.py vs xlsform_cht.py are NOT duplicates**: 1116 lines each is a coincidence (48.6 KB vs 39.9 KB). CHT extends CDSS extends XLSForm. They overlap only in intentional overrides (export, generate_export, process_export, validate, retrieval_expression, get_empty_label, table_call_expression, tricc_operation_get_inherited_value).

### strategies/registry.py
- Kind: utility (registry). Pattern: decorator registry plus factory lookup. 241 lines, 70% covered (misses :61,84,109,138,141,151-155,168-172,185,188,196-200,214,236,241: the TypeError, duplicate-name warning and list_* paths).
- Public: `register_*_strategy`, `get_*_strategy`, `list_*_strategies`, `input_extensions`, `all_input_extensions`.
- Dependents: runner.py, converters/project_config.py, every strategy module, tests. Outbound: none.
- Smells:
  - Copy-pasted trio (register x3, get x3).
  - Dead branch: the "Fallback: try class name" check at :138-141 and :168-172 repeats the identical `in` test (unreachable; setdefault already covers class names).
  - `Dict[str, Type]` is untyped (no base-class bound).
  - `input_extensions` (:151), `all_input_extensions` (:158) are used by runner; check before touching.

### strategies/__init__.py
- Kind: adapter/bootstrap. Imports all strategies for decorator side effects. 100% covered.
- Imports `DHIS2Strategy` (:35), which was not registered until #117.
- `__all__` lists only registry functions; the `# noqa: F401` classes are not exported.
- Circular-import risk: it imports every strategy, and strategies import the registry from a submodule, which is safe only because registry imports nothing.

### strategies/input/base_input_strategy.py
- Kind: strategy base plus shared loader utilities. 83% covered (misses 51-53, 56-58, 72-76, 101, 128, 168, 174, 196, 200, 236, 262-263, 279, 286, 309-319).
- Not a real ABC: `class BaseInputStrategy:` (:24) uses `@abc.abstractmethod` without `abc.ABC`, so abstractness is not enforced.
- `execute(in_filepath, media_path)` at :127 lacks `self`; vulture reports `in_filepath` unused.
- `execute_linked_process` :31 is 90 lines with deep nesting. Mutable class attrs `processes = ["main"]`.
- Terminology/library/decision-table loading (:156-290) is static helpers unrelated to input parsing (SRP).
- Dependents: runner.py, input/drawio, input/yaml, tests. Outbound: models.tricc, visitors.tricc, converters.utils.

### strategies/input/drawio.py
- Kind: input strategy (parser). 414 lines, 70% covered; uncovered 372-414 (`walkthrough_link_out_node`) and 169-179, 243-271.
- `linking_nodes` :181 is 98 lines; `walkthrough_goto_node` :281 is 89 lines with a 6-arg signature and deep nesting. Emits the instance=-1 DeprecationWarning at :288.
- Unused imports (flake8): `os` (:2), `TriccIntervention` (:24).
- Dependents: runner, strategies/__init__, input/yaml, tests.

### strategies/input/yaml.py
- Kind: parser plus pydantic schema (YamlModel/Node/Edge/Activity/Group/Option). `YamlStrategy` is registered. 1173 lines, 88% covered.
- God functions: `_create_node` :904 (124 lines), `_build_activity` :730 (117 lines).
- Swallowed errors: `except Exception: pass` at :1093 (`parse_expression`), :1104 (text injection), :1081 (`load_expressions`, with an apology comment). Parse failures in YAML expressions are silently ignored.
- `process_pages` :1153 and `linking_nodes` :1169 bind or instantiate `DrawioStrategy` via `__new__` plus `__get__` hacks (`temp.walkthrough_goto_node = DrawioStrategy.walkthrough_goto_node.__get__(...)`). This is a hidden YAML-to-Drawio coupling (inheritance or a shared mixin is the natural shape).
- Mixed concerns in one file: pydantic schema, templating (`_yaml_template/_render/_static_used`), builder.
- Dependents: strategies/__init__, input/__init__, 13 test files.

### strategies/input/param_build.py
- Kind: template instantiation engine (domain service, `ParamBuild`). 680 lines, 95% covered.
- `ParamBuild.__init__` takes 8 args (:393). `run` :419 is 91 lines.
- Vulture 100%: `caller_env` unused in `_dynamic_adder` (:554).
- Dependents: converters/retrieval, converters/cql_library, models/params, input/drawio, input/yaml. It is not an input strategy despite its location.

### strategies/input/__init__.py
- Re-export only. 100% covered. Duplicates the `strategies/__init__` imports (harmless).

### strategies/output/base_output_strategy.py
- Kind: strategy base, template method. 157 statements, 90% covered (misses 59, 99, 159, 165, 173, 181, 185, 189, 193, 213, 274, 286, 313-315).
- Contains the whole operator dispatch table (`tricc_operation_*`, :191-301).
- `tricc_operation_or_and` (:211) has no override and is not referenced by name anywhere else. It is reachable only via the dynamic name `or_and` (check `TriccOperator.or_and`, not confirmed dead).
- Placeholder methods `generate_*` return None or `pass`.
- Dependents: every output strategy.

### strategies/output/xls_form.py (XLSFormStrategy)
- Kind: strategy-visitor (XLSForm builder). 1116 lines, 88% covered; the misses are scattered error branches.
- God function: `activity_export` :345 (164 lines). Class of about 1000 lines mixing relevance, calculate, DataFrame assembly, operator dispatch, `export`.
- Unused imports (flake8 F401): `clean_name` :14, `simplify_with_sympy` :15, `TriccNodeEnd` :21, `TriccNodeCalculateBase` :26, `is_ready_to_process`/`process_reference`/`get_node_expressions`/`set_last_version_false` :41.
- Pandas inplace deprecations at :434, 453-454, 507. `except Exception` at :1114 logs and returns False (the validate path).
- 6 uses of `.loc[len(df)] =` / iterrows / apply.
- Dependents: xlsform_cdss/cht, `strategies/__init__`, 10+ tests.

### strategies/output/xlsform_cdss.py (XLSFormCDSSStrategy)
- Kind: strategy (subclass). 676 lines, 44% reported. Uncovered 158-676 is entirely `add_tab_breaks_choice`, so the live code is well covered.
- **Confirmed dead**: `add_tab_breaks_choice` :157-676 (520 lines of hardcoded rows). The only reference anywhere is a commented-out call at xlsform_cht.py:64 (`# self.add_tab_breaks_choice()`); no tests, scripts or docs reference it.
- `_this`/coalesce helpers :53-122 contain a nested function at :74.

### strategies/output/xlsform_cht.py (XLSFormCHTStrategy)
- Kind: strategy (subclass), CHT/Medic export. 1116 lines, 77% covered (misses 765-831 `link_follow_up` and its helpers, 693-714, 1029-1047, 1081-1112).
- God functions: `get_cht_input` :87 (457 lines), `export` :709 (125 lines), `get_contact_inputs` :545 (71) / `get_contact_inputs_calculate` :617 (70, near-duplicates), `validate` :1025 (69).
- **Bug**: `validate()` (:1025) ends with `logger.info("Extracted ODK Validate JAR..."); return jar_path` at :1092-1093, inside the loop, so it returns a truthy path after the first file. `all_valid` (:1090) is never used, and the caller `if not self.validate(...)` at :860 can never fail. It looks like a splice with `_ensure_odk_validate_jar`. flake8 F841 on `xform_path` :1051 and `all_valid` :1090.
- Unused import: `zipfile` :8. Heavy pandas row-by-row work: 31 iterrows/.loc[len]/apply sites.
- `retrieval_expression`, `get_empty_label`, `table_call_expression` are CHT-specific overrides.

### strategies/output/xlsform_cht_hf.py (XLSFormCHTHFStrategy)
- Kind: strategy (subclass). 37 lines, 100% covered. Only stubs out contact inputs and the summary.
- **Bug**: `tricc_operation_age_{day,month,year}(self, exps)` (:30-36) take one argument, but the dispatcher calls `callable(ref_expressions, original_references)` (xls_form.py:547). That raises TypeError, not the intended NotImplementedError. vulture also flags `df_inputs`/`exps` as unused names.
- Dependents: only `strategies/__init__` (no direct test; coverage comes from the import).

### strategies/output/dhis2_form.py (DHIS2Strategy)
- Kind: strategy (exporter). 939 lines, 28% covered.
- Why low: it is **imported in strategies/__init__.py:35 but has no `@register_output_strategy` decorator** (the import at dhis2_form.py:17 is unused, flake8 F401). It is therefore not in `OUTPUT_STRATEGIES` and the CLI/runner cannot select it. The only tests construct it bare for decision-table serializers (tests/test_decision_tables.py:413-428, tests/test_output_capabilities.py:47-51 asserts it is unregistered). capabilities/README.md:20 documents it as unregistered.
- God functions: `export` :581 (133 lines), `generate_data_element` :259 (90), `activity_export` :388 (76). Local class `MockNode` at :363.
- Duplication: 56 of about 65 method names are shared with `openmrs_form.py`, including about 57 `tricc_operation_*` copies.

### strategies/output/openmrs_form.py (OpenMRSStrategy)
- Kind: strategy (exporter), registered (:35). 713 lines, 36% covered.
- Why low: registered but no end-to-end test; only `bare(OpenMRSStrategy)` in test_decision_tables.py:414-422 (a comment says "still abstract"). Lines 42-261 and 270-423 are untouched.
- `generate_question` :182 (80 lines), `activity_export` :269 (70). Near-clone of dhis2_form (see above).

### strategies/output/spice.py (SpiceStrategy)
- Removed by #117 (orphaned: never imported nor registered, no users).

### strategies/output/html_form.py (HTMLStrategy)
- Kind: strategy (exporter), registered. 229 lines, 50% covered (65-149, 159-180 untested).
- Tested only through a subclass stub in tests/test_output_walk_context.py:23,126. `execute` :64 overrides the base flow, and `export` :115 is a mostly unexercised renderer.

### strategies/output/__init__.py
- Exports only `BaseOutPutStrategy`. 100% covered.

### strategies/test/base_test_strategy.py and test_spec.py
- Kind: test-helper strategies, registered. 93% / 94% covered.
- `walk_nodes` :161 (60 lines). `node_entry` test_spec.py:335 (81 lines), `build_form_model` :580 (83 lines).
- `except Exception` at test_spec.py:168, 183 (tolerable, `# pragma: no cover`, best-effort naming).
- Dependents: runner.py:346, tests/test_test_spec_strategy.py.
- Pandas fillna FutureWarning at base_test_strategy.py:107.

### serializers/xls_form.py
- Kind: serializer (XLSForm row assembly). 827 lines, 74% covered (misses 85-97, 131-153, 216-230, 444-465, 554-564).
- God functions: `start_group` :105 (126 lines, 8 args), `generate_xls_form_export` :633 (125 lines, 10 args), `get_attr_if_exists` :484 (81 lines), `inject_more_info` :621 (7 args).
- Unused import: `NO_LABEL` :32. Unused variable: `past_instances` :126. Pandas dtype warnings at :277, 720, 737.
- Dependents: xlsform_cht(+hf), fhir_form, xls_form strategy, xls_form_translations, 7 tests. Circular dependency with `xls_form_translations`.

### serializers/dmn_instance.py, dmn_js.py
- Kind: serializers (decision table to XLSForm/JS). 97% / 100% covered. Dependents: xls_form strategy, xlsform_cht, tests. No smells found.

### serializers/js_expression.py
- Kind: serializer (`ChtJsExpressionRenderer`). 75 statements, 68% covered, with many one-line operator branches uncovered (19-102). Only xlsform_cht imports it.

### serializers/xls_form_translations.py
- Kind: serializer/util. 97% covered. Dependents: xls_form strategy, fhir_form, serializers/xls_form.

### serializers/planuml.py
- 9 lines, 0% covered. **Confirmed dead**: `print_plantuml(start_page): pass` plus an unused `plantuml` logger. No importer anywhere in tricc_oo, tests, scripts or docs. It is an empty stub.

### serializers/__init__.py
- Empty file.

### vulture (min-confidence 80) and flake8 F401/F841 hits in scope
- vulture: serializers/xls_form.py:32 `NO_LABEL`; base_input_strategy.py:127 `in_filepath`; param_build.py:554 `caller_env`; xls_form.py:15 `simplify_with_sympy`, :41 `get_node_expressions`, `set_last_version_false`; xlsform_cht.py:8 `zipfile`; xlsform_cht_hf.py:19,22 `df_inputs`, :30,33,36 `exps`.
- flake8: serializers/xls_form.py:32 F401, :126 F841; input/drawio.py:2 `os`, :24 `TriccIntervention`; dhis2_form.py:17 `register_output_strategy`; output/xls_form.py:14,15,21,26,41 (x4); xlsform_cht.py:8 `zipfile`, :1051 `xform_path`, :1090 `all_valid`.

#### Confirmed dead code / removal candidates
- tricc_oo/serializers/planuml.py:1-9. `print_plantuml` is a no-op stub with no references (confirmed dead, delete the file).
- tricc_oo/strategies/output/xlsform_cdss.py:157-676. `add_tab_breaks_choice` is 520 lines; the only reference is the comment at xlsform_cht.py:64 (confirmed dead; drops the file from 676 to about 156 lines and lifts CDSS coverage to about 100%).
- tricc_oo/strategies/registry.py:138-141 and :168-172. Duplicate `in` check that can never differ (unreachable).
- Unused imports listed above: xls_form.py:14,15,21,26,41; xlsform_cht.py:8; drawio.py:2,24; serializers/xls_form.py:32; dhis2_form.py:17 (used since #117).
- Unused locals: serializers/xls_form.py:126; xlsform_cht.py:1051,1090; param_build.py:554 (`caller_env`); xlsform_cht_hf.py parameter names.
- Not dead but orphaned: `DHIS2Strategy` (imported, unregistered; registered by #117). The orphan `SpiceStrategy` was removed by #117.

#### Refactor candidates (ranked by value)
1. Fix `XLSFormCHTStrategy.validate` (xlsform_cht.py:1025-1093): return `all_valid`, validate every file, drop the stray `return jar_path` (real bug; the CHT validation gate never fails the build).
2. Fix XLSFormCHTHF `tricc_operation_age_*` signatures (xlsform_cht_hf.py:30-36) to accept `original_references=None`.
3. Delete dead `add_tab_breaks_choice` (-520 lines) and `serializers/planuml.py`; remove the unused imports listed above (a mechanical flake8 cleanup).
4. Decide the status of DHIS2/OpenMRS (registered? supported?; #117 registered DHIS2 and removed Spice). Either register them with tests or move them under `capabilities/`/mark experimental; they hold 1,996 lines at 28-38% coverage. Merge the dhis2/openmrs duplicated `tricc_operation_*` dispatch into a shared mixin (56 method names in common).
5. Split the god functions: `get_cht_input` (457 lines), `activity_export` xls_form.py:345 (164), `start_group` :105 (126), `generate_xls_form_export` :633 (125; 10 args), `_create_node` yaml.py:904 (124), `_build_activity` :730 (117), `export` cht :709 (125) / dhis2 :581 (133).
6. Replace the YAML-to-Drawio `__new__`/`__get__` borrowing (yaml.py:1153-1173) with a shared mixin or base-class methods; make `BaseInputStrategy` a proper `abc.ABC` and fix the `execute` signature (:127).
7. Replace swallowed `except Exception: pass` in yaml.py:1081, 1093, 1104 with logging or specific exceptions.
8. Collapse registry copy-paste into one generic `_Registry` class (3 registers and 3 getters).
9. Pandas performance and deprecations: `.loc[len(df)] =` append loops and `inplace=` (xls_form.py:434, 453-454, 507; xlsform_cht.py:67; 31 sites in CHT) are quadratic on large projects; build lists of rows then one DataFrame.
10. Move terminology/library/decision-table loaders out of `BaseInputStrategy`, and `ParamBuild` out of `strategies/input/` (it is a converter used by models/params).

---

# Part D. models/, visitors/, text/, runner, cli
## Core inventory: models, visitors, text, runner, cli

Paths relative to repo root (.worktrees/tricc-code-quality). Coverage from /tmp/claude-1000/cov0.txt. "Test-only" = referenced solely from tests/.
Layering note (global): `models/*` import `converters/*` (base.py:9, calculate.py:11, tricc.py:7, params.py:30/271, project_config.py:9/74, decision_table.py:349/381/392/421 lazy) and `models/params.py:338` imports `visitors/constant_eval` (upward; constant_eval imports models.base: cycle hidden by lazy import). `visitors/tricc.py` imports converters (tricc_to_xls_form:63, xml_to_tricc:3172, fhir.populate_helper:510/617/4594, cql_to_operation:61, datadictionnary:62). `text/model.py:85` lazily imports `visitors/text_injection` which imports `text/*` (text<->visitors cycle).

### tricc_oo/__init__.py (7 lines, 100%)
- Kind: package marker; only `__version__ = "1.0.2"`. Docstring is stale ("pyfhirsdc ... XLS to Fhir SDC"). Inbound: pyproject/cli only by import of package. No deps.

### tricc_oo/models/__init__.py (4 lines, 100%)
- Kind: re-export shim, `from .base/.calculate/.tricc/.ordered_set import *` (flake8: noqa). Wildcard imports hide the public surface; not re-exported: params, project_config, decision_table, lang, ocl.

### tricc_oo/models/base.py (1622 lines, 58%)
- Kind: domain model + expression algebra (pydantic). Patterns: enum (TriccNodeType 25-77, TriccOperator 445-528), module-level memoisation `_AND_JOIN_CACHE/_OR_JOIN_CACHE` (984-1008, keyed on `id()` of args; cleared by `clear_operation_join_cache` 990, called from visitors/tricc.py:3573).
- Public: TriccBaseModel 91, TriccEdge 177, TriccGroup 186, TriccNodeBaseModel 305, TriccValueMixin 380, TriccStatic 427, TriccReference 436, TriccOperation 606-855 (250 lines), and_join/or_join/nand_join/not_clean, simplify_with_sympy 1195, get_repeat 231, label_text_for_name 258.
- Inbound: ~55 files (tests, converters, strategies, serializers, visitors, text). Outbound: converters.utils (9, upward), models.ordered_set.
- Coverage gaps: 1213-1580 (the sympy simplifier body, 370 lines untested) and 1585-1619, 1039-1060, 1084-1192.
- Smells: GOD FUNCTION `simplify_with_sympy` 1195-1580 (386 lines). `from sympy.functions import Abs, sign` unused (1225, F401). `simple_and_join` 1038-1060 confirmed dead (no ref anywhere; also begins with a stray `pass`). `simplify_with_sympy` is imported by strategies/output/xls_form.py:18 but the only call is commented out (xls_form.py:512), so it is effectively dead in production (only reachable from tests? grep: no tests either) and drags 4 helper funcs (`restore_istrue_wrappers`, `collect_istrue_references`, `contains_istrue_operation`, `apply_boolean_simplifications`) with it.
- Bug: `TriccValueMixin.get_datatype` 391 `str(type(self.value)) == "bool"` is never true (str(type) is "<class 'bool'>"). Deprecated pydantic API: `Config` class 324, `.copy()` 117/131, `update_forward_refs` 1622.
- Possibly unused enum members per vulture 60%: CAST_STRING 507, LENGTH 513, COUNT_SELECTED 516, SUM 523, FORMAT_DATE 523 (not verified against string-name lookups; low confidence). `END_NODE_FORMAT` 22, `media_nodes` 80, `target_external_id` 182, `ref_def` 321 flagged 60% (unverified).

### tricc_oo/models/calculate.py (293 lines, 75%)
- Kind: domain model (calculate/bridge/rhombus/end/wait node classes, pydantic mixins). 25 small classes; `get_node_from_id` 212, `get_node_from_list` 287.
- Inbound: ~50 (tests, converters, strategies, visitors). Outbound: models.base, models.tricc (and tricc imports calculate: circular pair resolved by `update_forward_refs` at 293), converters.utils:11 (upward).
- Uncovered: 31-37, 130-148 (TriccRhombusMixIn body), 167-171, 201-205.
- Smell: `TriccNodeDisplayCalculateBase.to_fake` 30-37 confirmed dead (no ref anywhere) and broken (mutates `vars(self)`, returns None).

### tricc_oo/models/tricc.py (689 lines, 88%)
- Kind: domain model (activity, select/input nodes, TriccIntervention 540-681 aggregate root). `TriccNodeActivity` 87-307 with `make_instance` 118-191 (74 lines) and `update_nodes` 215-281.
- Inbound: ~55. Outbound: models.base, models.calculate, converters.utils:7 (upward).
- UNREACHABLE CODE: 78-81: `elif self.reference: return self.reference` is followed by `logger.critical("Cannot get reference from a sting")` (line 81, after the return, so never runs; uncovered 80). `get_references` also falls off the end returning None when `reference` is falsy (typed callers expect a set).
- `TriccIntervention.get_keyword_trad` 623 confirmed dead (no `self`, no refs; "TODO manage trad properly"). Uncovered: 175-213 (parts of make_instance/update_nodes), 251-259, 455-461.
- `TriccNodeActivity` mutable class-level defaults (`edges: List = []`, `unused_edges` 98-100) rely on pydantic copying.

### tricc_oo/models/ordered_set.py (161 lines, 91%)
- Kind: utility collection (insertion-ordered set over OrderedDict). O(1) membership. Inbound: ~20 (visitors/tricc.py, strategies, text, tests). No deps.
- `same_members` 89 and `find_first` 142 test-only (tests/test_ordered_set.py). `find_prev` is a linear reverse scan (150-157), used per node in `set_last_version_false` (visitors/tricc.py:304) = O(n^2) over a walk.
- vulture `source_type` 160 is a required pydantic hook arg (false positive).

### tricc_oo/models/params.py (914 lines, 95%)
- Kind: parser/binder for call parameters (ParamSpec 104, parse_param_shorthand 177, coerce_value 213, fold_argument 315, render_value 369, Template 524, `compute_effective` 623, `bind` 739-848 (110 lines, 8 args)). Inbound: converters, strategies/input, tests. Outbound: converters.cql_to_operation (lazy 271), converters.utils:30, models.base, visitors.constant_eval (lazy 338, upward).
- Swallowed error: `_parse_arg` 269-276 `except Exception: return None`. `bind` is a god function and long param list. `ParamSpec._check` 156 test-only (tests/test_yaml_edge_labels.py); `_name`/`_type` 143/150 flagged but are pydantic validators (false positive).

### tricc_oo/models/project_config.py (355 lines, 93%)
- Kind: pydantic config model (tricc.yaml): TriccProjectConfig 234, TriccInterventionConfig 103, TriccInterventionStart 33. Inbound: runner.py, converters.project_config, tests. Outbound: converters.cql_to_operation (74, lazy), converters.duration:9 (upward). All vulture hits are pydantic validators (false positives). Classes 100+ lines each: TriccInterventionConfig 103-202, TriccProjectConfig 234-340.

### tricc_oo/models/decision_table.py (730 lines, 89%)
- Kind: model + parser/codec/validator for DMN-like YAML tables (decode_table 184, encode_table 244, parse_cell 340, compile_table 525, table_problems 563, matching_rows 700, tests_overlap 658). Inbound: converters, serializers, strategies, visitors/calls, tests. Outbound: converters.feel_cell/feel parser (lazy imports 349-421; upward).
- Dead/test-only: `DecisionTable.input_index` 88 confirmed dead (no ref); `unused_tables` 727-730 confirmed dead; `evaluate_table` 712-724 test-only (3 test files); `_IndentDumper.increase_indent(indentless)` 240 is an override param (false positive).

### tricc_oo/models/lang.py (71 lines, 56%)
- Kind: singleton translation registry (SingletonLangClass, polib). Inbound: serializers/strategies/tests. No deps.
- Smells: `__new__` singleton but `__init__` re-runs per call and resets `po_file` (line 10) on every `SingletonLangClass()`; class-level `entries = []` shared mutable (6); `entries` is a list with `message not in self.entries` (33) = O(n) per translated string, O(n^2) over a project (should be a set/dict). `join_trads` 63-68 confirmed dead and broken (no `self`, `{**trads_1, **trads_1}`). `add_trad` 17 and `to_po_file` 70 test-only (tests/build.py).

### tricc_oo/models/ocl.py (266 lines, 99%)
- Kind: pydantic DTOs for Open Concept Lab. Inbound: converters/codesystem_to_ocl.py, xml_to_tricc.py (get_data_type). Confirmed dead classes (no reference anywhere): `OclGet` 137, `OCLCollection` 206, `OCLUser` 211, `OCLMappingInternal` 216, `OCLMappingExternal` 221, `OCLOrganisation` 227, `OCLSourceVersion` 263. `OclConstants` 16-106 is a 91-line constants class (only a few used).

### tricc_oo/visitors/__init__.py (0 lines) / visitors/utils.py (24 lines, 100%)
- utils: constants `PROCESSES`, `PROCESS_ORDER` (used by strategies/output/opensrp.py + tests). Inbound: strategies, visitors/tricc.py:59. A constants module living under "visitors".

### tricc_oo/visitors/tricc.py (4727 lines, 69%) - the god module
- Kind: strategy-visitor / graph-walk engine, plus graph surgery and expression generation. Patterns: callback visitor (`walktrhough_tricc_node_processed_stached(node, callback, ...)`, stash-and-retry worklist), memoisation (`_GNE_CACHE` 3566, keyed on id; cleared in `stashed_node_func` 2057 and in models.base), recursion guard (`EXPRESSION_GUARD` 3562, `RecursionGuard` from loop_guard), module-level mutable state (`_last_reordered_group` 69 dead, `_snippet_inject_seq` 3156, `_GNE_CACHE`).
- Inbound: 25 files (serializers/xls_form.py:32 imports ~15 names, strategies/output/*, strategies/input/*, converters, tests). Outbound: models.{base,calculate,tricc,ordered_set}, visitors.{calls,loop_guard,text_injection,utils}, text.model, converters.* (upward/sideways: tricc_to_xls_form, xml_to_tricc, populate_helper, cql_to_operation, datadictionnary).
- Function clusters (line ranges):
  - 72-458 VERSIONING / INHERITANCE: merge_node 72, get_max_version 85, version_filter 97, group_prev_versions_by_origin_signature 155, get_last_version 179, get_node_expressions 212, `set_last_version_false` 291-341 (assigns unique `_Vv_` versions to export-name peers), `get_version_inheritance` 344-432 (89; what a node inherits from prior instances/versions), merge_expressions 435.
  - 461-592 `load_calculate` (132 lines, 7 params + kwargs): walk callback that registers calculate nodes in `calculates`/`used_calculates`, resolves references, checks calls (CallState) and expands injected text.
  - 595-721 RELEVANCE PROPAGATION helpers: has_node_data_operation, `_iter_already_captured_sources` 615, get_already_captured_expression 651, nand/or_already_captured_expression 669/679 (hide a node already captured by a prior node's relevance), serialize_display_relevance 689.
  - 725-849 ACTIVITY WAIT / BRIDGE injection: get_activity_wait 725, get_bridge_path 763, inject_bridge_path 797, inject_node_before 824.
  - 852-985 `generate_calculates` (110 lines) + add_calculate: creates a calculate node per reference needing one.
  - 1005-1255 `process_reference` (251 lines, 7 params): replaces reference-by-name with calculate/select nodes in each node's expression.
  - 1258-1672 `get_repeat_index_arg` 1258, `resolve_slot_scoped_children` 1292 (81), `process_operation_reference` 1375-1664 (290 lines, 9 params; the biggest function), replace_code_reference 1667.
  - 1678-1729 add_used_calculate, select yes/no / not-available options.
  - 1737-2160 WALK ENGINE: stash_next_nodes 1737, `walktrhough_tricc_node_processed_stached` 1756-1949 (194; typo in name; 10 params; mutable default `node_path=[]` at 1766), walkthrough_tricc_next_nodes 1952, walkthrough_tricc_option 1991, get_next_version 2032, `stashed_node_func` 2056 (outer loop, calls check_stashed_loop), is_ready_to_process 2112, is_prev_processed 2128.
  - 2163-2711 LOOP DIAGNOSTICS: print_trace 2163, reverse_walkthrough 2189, get_prev_node_by_name 2248, iter_node_dependencies 2283-2366 (84), `generate_stashed_loop_mermaid` 2369-2573 (205), check_stashed_loop 2576-2647, get_all_dependant 2659-2711.
  - 2717-3434 GRAPH SURGERY: set_prev_next_node 2727, set_next_node 2758, set_prev_node 2806, replace_node 2836, convert_structural_node_to_bridge 2884, sync_prev_next_from_edges 2949, `replace_snippet_ends_with_bridge` 2993-3088 (96), import_activity_nodes_into_parent 3108, clone_activity_for_snippet 3159, sync_slot_versions_on_activity 3202, `inject_activity_as_snippet` 3243-3413 (171), replace_*_node 3416-3434.
  - 3438-3556 ORDERING: priority constants 3438-3447, `reorder_node_list` 3449-3517 (priority sort of stash list), loop_info/has_loop/get_extended_next_nodes.
  - 3560-3785 EXPRESSION GENERATION: caches + guard 3562-3580, get_node_expression 3583, `_get_node_expression_uncached` 3633-3785 (153), applicability/skip expressions 3788-3867.
  - 3870-4025 DIAGNOSTICS: export_diags, get_accept_diagnostic_node, `create_determine_diagnosis_activity` 3944 (82).
  - 4028-4568 TERMS: `get_prev_node_expression` 4028-4136 (109), count/add/rhombus/factor/calculation terms 4139-4510 (`get_rhombus_terms` 4279 82 lines, `get_calculation_terms` 4422 87), selected-option expression helpers 4545-4569.
  - 4572-4727 generate_calculate 4572, generate_base 4619 (72), get_process 4692.
- Coverage 69%; big uncovered blocks: 825-849 (inject_node_before), 900-933, 1010-1038 (remote refs), 1189-1239, 2008-2018, 2165-2277 (print_trace, reverse_walkthrough, get_prev_node_by_name), 2585-2644 (check_stashed_loop), 3892-4025 (diagnostic-node creation), 4204-4412 (count/add/rhombus/factor terms), 4470-4487.
- Dead: `get_select_not_available_options` 1699, `print_trace` 2163, `get_prev_node_by_name` 2248, `replace_prev_next_node` 3416, `has_loop` 3530: confirmed dead (zero references in tricc_oo, tests, scripts, docs). Module constant `ONE_QUESTION_AT_A_TIME = False` 66 is never set elsewhere so branches 3745-3758 are constant-dead; `_last_reordered_group` 69 only appears in commented code (1937-1940); unused import `get_export_name` 63 (F401). Unused parameter `strict` in `is_ready_to_process` 2112 (vulture 100%, never read; callers pass it: strategies/output/openmrs_form.py:341, dhis2_form.py:210/513, serializers/xls_form.py:647, visitors/tricc.py:482), so the argument is a misleading no-op.
- Complexity/perf: `stashed_node_func` 2073-2104 copies the whole stash (`stashed_nodes.copy()` 2077/2084) every loop iteration = O(n^2); `reorder_node_list` 3449 builds `{n.activity for n in processed_nodes}` (3453) on every call, called once per processed node (1937) = O(N * processed); `set_last_version_false` 291 -> `get_export_version_peers` 285 scans all `processed_nodes` (list comprehension) twice per node when not an OrderedSet, and `OrderedSet.find_prev` is a linear reverse scan; `get_all_dependant` 2659 does `next(... for sn in stashed_nodes ...)` and `next(... for pn in processed_nodes ...)` per reference (2693-2700, quadratic, diagnostics path only); `path_len` recomputed with `max(..., *[...])` list builds on every callback (1770-1777); `get_references()` recomputed 19 times in this file (e.g. 442-443 calls it twice per node in a comprehension, 1433-1434 twice in a row, 1398 twice) with no caching on TriccOperation.
- Swallowed errors: `except Exception: pass` at 2322, 2331, 2350 (iter_node_dependencies; hides real errors from get_references). `print(...)` in library code at 1011.
- Dead commented code: 1937-1940, 874, 3519 and 39 commented statement lines in all. Mutable default arg `node_path=[]` 1766. Inconsistent naming "walktrhough ... stached". Deep nesting: process_operation_reference, walktrhough (4+ levels of if/for/if). Repeated option/yes-no builders.

### tricc_oo/visitors/calls.py (764 lines, 93%)
- Kind: strategy-visitor / validator for function-call nodes. Pattern: state object (`CallState` 147-572, a 426-line class: god class) with lazy imports to break the cycle with visitors/tricc (458, 517, 536) and converters. Public: FunctionCall 75, instantiate_if_pending 118, fold_nulls 604, check_project_calls 651, write_data_needs 714, inline_function_call 739.
- Inbound: visitors/tricc.py:60, runner.py, strategies input/output, tests. Outbound: models.base/calculate/decision_table, converters (call_binding, cql_library, datadictionnary, decision_table, fhir.concept_mapper, retrieval, utils) and visitors.tricc/constant_eval (lazy). 20+ function-level imports = cycle workaround.
- Swallowed error: `_fold` 638-648 `except Exception: return None`; line 648 `value if value is not None else None` is a no-op expression. Uncovered 613-647 (fold_nulls paths), 131-141.

### tricc_oo/visitors/constant_eval.py (414 lines, 94%)
- Kind: evaluator (visitor over TriccOperation with a dispatch of `_plus/_minus/...` helpers, `_Evaluator` 103-192). Inbound: models/params.py (upward), visitors/calls.py. Outbound: models.base, converters.cql_to_operation (lazy 204). Clean; no dead code.

### tricc_oo/visitors/expression_checks.py (104 lines, 98%)
- Kind: validator (unknown-function check). Inbound: runner.py, converters. Outbound: converters.{decision_table,lang,cql_library}, models.base. Clean.

### tricc_oo/visitors/loop_guard.py (363 lines, 95%)
- Kind: utility / guard (LoopGuard 132, RecursionGuard 166-345 = 180-line class, context-manager frames). Inbound: visitors/tricc.py:19, tests. No tricc_oo deps. Uncovered 88-89, 125-128. `_RecursionFrame.__exit__(exc_type, tb)` unused args (361) are protocol params. `describe_node` 93-107 `except Exception: pass` swallows errors (106).

### tricc_oo/visitors/text_injection.py (219 lines, 73%)
- Kind: serializer/adapter between TriccText docs and per-format strings (xhtml, markdown, plain, JS-concat). Inbound: visitors/tricc.py, converters, serializers, strategies/output (~12 files). Outbound: models.base, tricc_oo.text.*. `parse_injection_text` 49 test-only. Uncovered 136-146, 169-188 (`_as_doc`).

### tricc_oo/visitors/xform_pd.py (289 lines, 15%)
- Kind: adapter (pandas post-processing of CHT xlsform: `make_breakpoints` 31-139, `get_tasksstrings` 142, `get_task_js` 170-289: 120 lines, 13 params). Inbound: only strategies/output/xlsform_cht.py:34. No tricc_oo deps. Weak coverage (74 of 87 lines missed).
- BUG: `chf_clean_name(s, remove_dots=False)` 18-26 shadows `remove_dots()` (14) with its own boolean param, so `remove_dots(s)` at 21 raises TypeError; both helpers are referenced nowhere else (confirmed dead: `remove_dots`, `chf_clean_name`). Header says "Created ... @author kluera" (legacy file).

### tricc_oo/text/__init__.py, model.py, parse.py, render.py, schema.py (27/87/656/299/142 lines, 100/89/94/97/89%)
- Kind: rich-text document model: parse.py = parser/codec (html/markdown/plain/json -> normalized doc; `from_message_json` 579-656 78 lines, `_split_interps_inline` 219-267, `_blocks_from_tokens` 435-474), render.py = serializer (plain, markdown, xhtml, concatenate operation), schema.py = validation helpers, model.py = `TriccText` 22-87 (pydantic wrapper).
- Inbound: visitors/text_injection.py, visitors/tricc.py:9, converters, serializers, strategies/output, tests/text. Outbound: models.base + ordered_set (model.py, render.py), plus lazy `visitors.text_injection` (model.py:85; layering cycle text -> visitors -> text). No dead functions found (all referenced). Uncovered tiny: parse.py 625-628, 645; model.py 51-53, 60, 69, 79.

### tricc_oo/runner.py (452 lines, 73%)
- Kind: orchestration (build jobs from input files, run input strategy -> visitors -> output strategy). Registry lookups (`strategies.registry`, `get_test_strategy`). Public: `run_project_build` 355-436 (82), `run_grouped_export` 312 (10 params), `run_one_export` 284 (12 params), `load_input_project` 240 (10 params), build_grouped_jobs 114, collect_local_files 79, `_link_follow_ups` 439.
- Inbound: cli.py, tests (17 files + tests/regression). Outbound: converters.{capabilities,project_config}, models.project_config, strategies.{input,registry}, visitors.{calls,expression_checks}.
- Smells: broad `except Exception` converting to log + exit code (109, 350, 368, 429): 109 and 350 swallow and continue (a failed test strategy / file read does not fail the build); long param lists above. `build_jobs` 173 and `run_one_export` 284 are test-only (tests/test_cli_runner.py, tests/regression/build_case.py). Uncovered 59-99 (local file collection), 445-452.

### tricc_oo/cli.py (126 lines, 46%)
- Kind: CLI (argparse; `parse_args` 53, `main` 101, `_setup_logger` 38). Inbound: console script, tests (1). Outbound: runner only. Uncovered 39-50 (logger setup), 102-116 (main body), 126.

#### Confirmed dead code / removal candidates
(no reference anywhere in tricc_oo, tests, scripts, docs unless noted)
- tricc_oo/models/tricc.py:81 unreachable `logger.critical` after `return` (vulture 100%).
- tricc_oo/models/tricc.py:623 `TriccIntervention.get_keyword_trad`.
- tricc_oo/models/calculate.py:30-37 `to_fake`.
- tricc_oo/models/base.py:1038-1060 `simple_and_join`; base.py:1225 unused `Abs, sign` imports (flake8 F401).
- tricc_oo/models/decision_table.py:88 `DecisionTable.input_index`; :727-730 `unused_tables`.
- tricc_oo/models/lang.py:63-68 `join_trads` (also broken).
- tricc_oo/models/ocl.py:137, 206, 211, 216, 221, 227, 263 unused classes (OclGet, OCLCollection, OCLUser, OCLMappingInternal, OCLMappingExternal, OCLOrganisation, OCLSourceVersion).
- tricc_oo/visitors/tricc.py:63 unused import `get_export_name` (F401); :1699 `get_select_not_available_options`; :2163 `print_trace`; :2248 `get_prev_node_by_name`; :3416 `replace_prev_next_node`; :3530 `has_loop`; :69 `_last_reordered_group` (only commented-code refs); :66 `ONE_QUESTION_AT_A_TIME` constant False (dead branches 3745-3758); :2112 unused `strict` arg (all 5 callers pass it).
- tricc_oo/visitors/xform_pd.py:14-26 `remove_dots`, `chf_clean_name` (and buggy).
- Effectively dead: models/base.py:1195-1619 `simplify_with_sympy` + 4 helpers (imported at strategies/output/xls_form.py:18, call commented at :512).
- Test-only (keep or inline into tests): models/ordered_set.py:89 `same_members`, :142 `find_first`; models/lang.py:17 `add_trad`, :70 `to_po_file`; models/decision_table.py:712 `evaluate_table`; models/params.py:156 `ParamSpec._check`; visitors/text_injection.py:49 `parse_injection_text`; runner.py:173 `build_jobs`, :284 `run_one_export`.
- vulture 80+ hits not otherwise listed: models/decision_table.py:240 `indentless` (override signature, false positive), models/ordered_set.py:160 `source_type` (pydantic hook, false positive), visitors/loop_guard.py:361 `exc_type`, `tb` (protocol, false positive).
- flake8 F401/F841 in scope: base.py:1225 (x2), visitors/tricc.py:63 only; no F841.

#### Refactor candidates (ranked by value)
1. Split visitors/tricc.py (4727 lines) into modules along the clusters above: versioning (72-458), reference/operation processing (1005-1672), walk engine (1737-2160), loop diagnostics (2163-2711), graph surgery (2717-3434), expression generation (3560-4568). Highest leverage; also breaks the converters<->visitors import tangle and removes 5 dead functions.
2. Break up the giant functions: `process_operation_reference` 1375 (290), `process_reference` 1005 (251), `generate_stashed_loop_mermaid` 2369 (205; move to a diagnostics module), `walktrhough_tricc_node_processed_stached` 1756 (194; also fix name and mutable default), `inject_activity_as_snippet` 3243 (171), `_get_node_expression_uncached` 3633 (153), `load_calculate` 461 (132), `simplify_with_sympy` 1195 (386, or delete as dead).
3. Fix the quadratic hot spots in the walk: `stashed_nodes.copy()` per iteration (visitors/tricc.py:2077/2084), `active_activities` rebuilt per `reorder_node_list` call (3453), peer scans in `set_last_version_false`/`OrderedSet.find_prev`, `Lang.entries` list membership (models/lang.py:33), per-reference `next()` scans in `get_all_dependant`; cache `get_references()` on TriccOperation.
4. Fix layering: move `constant_eval` below models (params.py:338), stop models importing converters.utils (get_rand_name/generate_id belong in a util module under models or a neutral `utils`), move `get_list_names` and friends used by visitors/tricc.py:63 out of converters.tricc_to_xls_form, resolve text<->visitors cycle (text/model.py:85).
5. Delete confirmed-dead code listed above (about 20 functions, 7 OCL classes, unreachable line, unused imports); decide on `simplify_with_sympy`.
6. Replace `except Exception: pass` blocks (visitors/tricc.py:2322/2331/2350, loop_guard.py:106) with narrow handlers or logging; same for runner.py:109/350 which hide failures behind exit code 0.
7. Fix real bugs found: models/base.py:391 (`str(type(...)) == "bool"`), visitors/xform_pd.py:18-21 (shadowed `remove_dots`), models/lang.py:63 `join_trads`, visitors/tricc.py:2659 `get_all_dependant` can hit unbound `cur_path` if `loop` is empty (line 2707; the empty-loop branch is uncovered), models/lang.py singleton `__init__` resetting `po_file`.
8. Pydantic v2 migration warnings: `Config` classes (base.py:324, tricc.py:23), `.copy()` (base.py:117/131), `update_forward_refs` (base.py:1622, calculate.py:293).
9. Refactor long parameter lists into context objects: `walktrhough...` (10 params + kwargs), `run_one_export` (12), `load_input_project` (10), `run_grouped_export` (10), `get_task_js` (13), `bind` (8), `process_operation_reference` (9), `resolve_slot_scoped_children` (9).
