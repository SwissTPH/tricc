# @tricc/capabilities-fhir changelog

## 1.5.0 (2026-12-27)

- `features` lists `function_bodies` (feature/20261227-function-bodies.md): FHIRStrategy writes a project calculate function once (a `define function` in the Helper library) and calls it. It is the switch the build reads (`declares_feature`), replacing the `function_calls` class flag; an output without it writes one hidden calculate per distinct call. `@tricc/capabilities-opensrp` inherits it.

## 1.4.0 (2026-12-26)

- Generated from `FHIRStrategy`'s `capabilities` declaration (feature/20261226-statements-from-code.md, SwissTPH/tricc#210) by `scripts/gen-capabilities.py`, with its `package.json`; CI fails when it is not up to date.
- `description_key` (`output.fhir.description`): the translation key of `description` (English in `@tricc/lang` 1.6.0 `texts/en.json`); the names in `retrieval_contexts`, `populate_contexts` and `features` are keys too (`capability.context.<name>`, `capability.feature.<name>`).

## 1.3.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): FHIRStrategy's own texts about `AgeInDays` / `AgeInMonths` / `AgeInYears` (CQL only, the Helper library's age of the FHIR Patient), `DateTimeToDecimal` and `FormatDate`, by translation key (English in `@tricc/lang` 1.5.0 `texts/en.json`). The statement's `operators` and `functions` are now generated from the strategy (`@implements`, `scripts/gen-capabilities.py`), unchanged.

## 1.2.0 (2026-12-24)

- `features` lists `runtime_segment_dispatch` (feature/20261224-dmn-dispatch.md, SwissTPH/tricc#207): a dispatch between segments that patient data leaves open is written by FHIRStrategy, one segment per remaining target started by its row condition (`enableWhen` on its group). `@tricc/capabilities-opensrp` inherits it through `extends`. The feature is listed in the statement schema of `@tricc/lang` 1.4.0.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `fhir`, the tricc.yaml `outputs.fhir` block FHIRStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.1 (2026-12-17)

- `features` lists `decision_table_calls`: since fix/20261209-fhir-decision-table-contained-lookup.md, FHIRStrategy reads a large decision table from a Parameters contained in the Questionnaire instead of writing it inline (the change shipped in tricc without a version bump, so 1.0.0 still said inline only).

## 1.0.0 (2026-11-25)

- First statement: what FHIRStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
