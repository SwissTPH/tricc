# @tricc/capabilities-opensrp changelog

## 1.2.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): the texts OpenSRPStrategy inherits from FHIRStrategy (same keys as `@tricc/capabilities-fhir` 1.3.0), listed in full. `add` / `remove` are now generated from the strategy, unchanged.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `opensrp`, the tricc.yaml `outputs.opensrp` block OpenSRPStrategy reads, with `app_id` (an id, a comma-separated list or a list of them, default `cdss`). The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what OpenSRPStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
