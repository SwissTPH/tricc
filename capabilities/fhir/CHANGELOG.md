# @tricc/capabilities-fhir changelog

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `fhir`, the tricc.yaml `outputs.fhir` block FHIRStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.1 (2026-12-17)

- `features` lists `decision_table_calls`: since fix/20261209-fhir-decision-table-contained-lookup.md, FHIRStrategy reads a large decision table from a Parameters contained in the Questionnaire instead of writing it inline (the change shipped in tricc without a version bump, so 1.0.0 still said inline only).

## 1.0.0 (2026-11-25)

- First statement: what FHIRStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
