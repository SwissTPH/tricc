# @tricc/capabilities-fhir changelog

## 1.2.0 (2026-12-24)

- `features` lists `runtime_segment_dispatch` (feature/20261224-dmn-dispatch.md, SwissTPH/tricc#207): a dispatch between segments that patient data leaves open is written by FHIRStrategy, one segment per remaining target started by its row condition (`enableWhen` on its group). `@tricc/capabilities-opensrp` inherits it through `extends`. The feature is listed in the statement schema of `@tricc/lang` 1.4.0.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `fhir`, the tricc.yaml `outputs.fhir` block FHIRStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.1 (2026-12-17)

- `features` lists `decision_table_calls`: since fix/20261209-fhir-decision-table-contained-lookup.md, FHIRStrategy reads a large decision table from a Parameters contained in the Questionnaire instead of writing it inline (the change shipped in tricc without a version bump, so 1.0.0 still said inline only).

## 1.0.0 (2026-11-25)

- First statement: what FHIRStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
