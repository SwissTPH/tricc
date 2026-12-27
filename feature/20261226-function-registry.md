# A function registry in code: functions.json and the output functions generated from it, with their docs

| Field | Value |
| --- | --- |
| **Status** | Implemented (2026-12-26, phases 1–4; RFC #209) |
| **Branch target** | `feature/function-registry` → `develop` |
| **Scope** | `tricc_oo/lang` (function registry, generated `functions.json`), `tricc_oo/strategies/output/*` (implementations registered by decorator), `tricc_oo/visitors/constant_eval.py`, `capabilities/*` (generated `functions` / `operators` / docs), generators + the `lang-drift` check, `@tricc/lang`, `@tricc/capabilities-*` |
| **Related** | SwissTPH/tricc-frontend#189 (showing the docs in the CQL editor); `feature/20261125-expression-languages.md` §1.3 (the catalogue this generates instead of hand-writing); `feature/20261125-output-capabilities.md` (the statements); SwissTPH/tricc#207; `feature/20261226-statements-from-code.md` (SwissTPH/tricc#210: the statements are now generated **flattened**, without `add` / `remove`, from the class declarations; it supersedes this spec's statement layout and versions) |
| **RFC** | SwissTPH/tricc#209 |

## Part I — Business description

### The problem
What a CQL function is (`functions.json`) and which output implements it (each capability statement's `functions` and `operators`) are written by hand, apart from the Python code that does the work. They can drift from the code, a test catches only part of it, and there is no place for an output to say how its version behaves: `AgeInMonths()` reads the CHT contact, the FHIR Patient, or a question in plain ODK; `HasCapability('patient')` is true for some outputs only. The editor shows only a signature.

### What changes
- A function is declared once, in Python, where it is defined: its name, parameters, return type, operator, what it reads, whether it can be evaluated at build, and a short description.
- Each output strategy registers what it implements, on the method that implements it, with an optional text saying how this output does it. The base output strategy holds the common implementation and text; a strategy only overrides what differs.
- `functions.json` and the function / operator lists of the capability statements are generated from this registry, with the docs. CI fails when a generated file is not up to date. Nothing about functions is written by hand any more.

## Part II — Technical specification

### 1. The function registry (`tricc_oo/lang/functions.py`)
- `@cql_function(name, params=[...], returns=..., operator=TriccOperator.X, reads="none|patient|…", alias_of=..., binds=..., doc="…")` (`doc`: the English text, see §4), on the function's Python evaluator when it has one (the foldable ones: the evaluator moves from `constant_eval` tables to the decorated function, `foldable` follows from having one), or `register_function(CqlFunction(...))` for one with no Python evaluation (`AgeInMonths`, the retrievals).
- `FUNCTIONS: Dict[str, CqlFunction]`, the single source for `cql_to_operation` (name → operator), `reads` (block scope), `constant_eval` (evaluators) and the generators.
- Project library functions declared `external` stay project data, added at load as today.

### 2. Output implementations (`tricc_oo/strategies/output/registry.py`)
- `@implements(TriccOperator.AGE_MONTH, doc="Months from the CHT contact's date of birth.")` on the method that writes the operator. Dispatch looks the operator up through the class MRO instead of `getattr(self, f"tricc_operation_{op}")`; the current names keep working during the migration (a method named by the convention counts as implementing, with no doc).
- An operator implemented by `BaseOutputStrategy` (or a shared parent) is inherited with its doc; a subclass registering the same operator replaces both.

### 3. Generated files
- `scripts/gen-lang.py`: `tricc_oo/lang/functions.json` from `FUNCTIONS` (same fields as today, plus `doc`).
- `scripts/gen-capabilities.py`: for each registered output strategy, its statement's `functions` (catalogue functions whose operator it implements) and `operators`, and `function_docs: [{"text": …, "functions": [...]}]`, the distinct output-specific texts. Other statement fields (contexts, features, options, limits) stay as they are in v1 (open question 3).
- `lang-drift` runs both generators and fails on a difference; `@tricc/lang` and the statements get minor versions; the editor reads them as today.
- Plugin strategies register the same way and generate their own statement with the same script.

### 4. Texts behind translation keys
- Every doc has a key: `cql_function.<name>.docs` for the common text (from `@cql_function`), `cql_function.<name>.docs.<output key>` for an output's own text (from `@implements`, the key of the strategy's statement, e.g. `cql_function.AgeInMonths.docs.cht`).
- The decorators give the English text. The generator writes the texts to `tricc_oo/lang/texts/en.json` (key → text) and only the keys to `functions.json` (`"doc": "cql_function.AgeInMonths.docs"`) and to the statements (`"function_docs": [{"key": …, "functions": […]}]`), grouped by text: outputs sharing one text share one key (the first output's).
- English only in v1. A translation is later a `texts/<lang>.json` with the same keys, falling back to English; nothing in the code changes.

### 5. Migration
1. Registry + generator producing a `functions.json` identical to today's (a test compares them), docs empty.
2. `@implements` on the built-in strategies; generated statement lists equal to today's (test).
3. Write the docs: the patient readers, `HasCapability` / `Output` / `OutputOption`, `DMN`, the date helpers.
4. Remove the hand-written parts; the naming convention becomes deprecated.

### Tests
Registry → `functions.json` round trip (identical to today at step 1); MRO inheritance and override of implementations and docs; distinct grouping of identical texts; drift check on a stale file; a plugin strategy's generated statement.

## Open questions

1. Generating the rest of the statements (contexts, features, options…) from code: SwissTPH/tricc#210 (Draft).

## Decisions

- 2026-12-26: implementations are registered by a decorator on the implementing method (`@implements(op, doc=…)`) (@delcroip).
- 2026-12-26: docs in English in v1, behind translation keys `cql_function.<name>.docs` (and `.docs.<output key>`), so translations can be added later (@delcroip).
- 2026-12-26: approved (@delcroip).
- 2026-12-26 (implementation): the registry and its helpers are Python modules in `tricc_oo/lang/`
  (`functions.py`, `evaluation.py` with the constant-evaluation outcomes and operand checks, re-exported by
  `constant_eval`, and `generate.py`); they are code of tricc_oo, not files of `@tricc/lang`.
- 2026-12-26 (implementation): `@implements(op, context=None, doc=None)`; no context is the strategy's
  `default_context` (`form`; FHIR: `library`), the FHIRPath writers say `context="inline"`. A strategy
  lists its contexts in `expression_contexts` and the deprecated naming in `operation_prefixes`.
  `@not_implemented(op, context=…)` takes an inherited operator away (CHT-HF ages) or marks a writer that
  refuses (FHIRPath `Min`, ages, …); the dispatch still calls it, so its message is kept. The base
  strategy's stubs that only raised `NotImplementedError` are removed.
- 2026-12-26 (implementation): catalogue functions without an operator that an output writes in its own
  library (FHIR's Helper retrievals) are a class attribute, `library_functions`; a test checks it against
  the Helper library source. Decision-table operators (`DMN`, `TUPLE`, `ZSCORE`, `IZSCORE`, `DMN_CALL`) stay
  out of `operators` / `functions` as before (`decision_table_calls`), so `DMN` has only a common text.
- 2026-12-26 (implementation): FHIR's statement lists `NATIVE` in `inline` although the FHIRPath writer
  refuses it (the old test fell back to the CQL writer). Kept as published: generating it would change the
  statement and make the capability check reject native calls in relevances. It is registered on a writer
  that raises, named in the test's `KNOWN_MISMATCHES`; to fix separately.
- 2026-12-26 (implementation): statements stay as they are (flattening is #210): a child's generated
  `operators` / `functions` are its `add` / `remove` against its parent's generated lists. `function_docs`
  is written in full in every statement that has own texts, child included (a reader needs no parent to
  show them), and left out of a statement with none (html, openmrs, xlsform, xlsform-cht-hf unchanged).
- 2026-12-26 (implementation): an output's text applies to every catalogue function of the operator.
  Texts are grouped over all outputs taken parents first, then by package id; a text's key is
  `cql_function.<first function of its group>.docs.<options.key of the first output having it>`, so one
  text for the three ages is one entry (`cql_function.AgeInDays.docs.cht`), and OpenSRP shares FHIR's keys.
  `texts/en.json` (all keys, sorted) is written by `scripts/gen-lang.py`; `functions.json` gets `doc` last.
- 2026-12-26 (implementation): XLSFormCHTStrategy re-registers the age writers (delegating to CDSS's) to
  carry its own text: it differs only through `default_dob_expression` (the contact's date of birth).
- 2026-12-26 (implementation): `@tricc/lang` 1.5.0 (`doc`, `texts/en.json`, schema `function_docs`);
  `@tricc/capabilities-fhir` 1.3.0, `-opensrp`, `-xlsform-cdss`, `-xlsform-cht`, `-dhis2` 1.2.0. The
  statements' `lang` range stays `^1.0.0`, as #208 kept it for `runtime_segment_dispatch`.
