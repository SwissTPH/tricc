# @tricc/capabilities-opensrp changelog

## 1.4.0 (2026-12-27)

- `features` lists `function_bodies`, inherited from `FHIRStrategy` (`@tricc/capabilities-fhir` 1.5.0, feature/20261227-function-bodies.md): a project calculate function is written once in the Helper library and called.

## 1.3.0 (2026-12-26)

- Generated from `OpenSRPStrategy`'s `capabilities` declaration (feature/20261226-statements-from-code.md, SwissTPH/tricc#210) by `scripts/gen-capabilities.py`, with its `package.json`; CI fails when it is not up to date.
- **Flattened:** the statement now lists everything (`contexts`, `operators`, `functions`, `retrieval_contexts`, `populate_contexts`, `data_types`, `features`, `limits`) instead of `add` / `remove` against its parent; `extends` only says where it comes from. The lists are what the 1.x statement resolved to through `extends`: nothing is added or removed. A reader that still applies `add` / `remove` for a published statement must read this one as it is.
- `description_key` (`output.opensrp.description`): the translation key of `description` (English in `@tricc/lang` 1.6.0 `texts/en.json`); the names in `retrieval_contexts`, `populate_contexts` and `features` are keys too (`capability.context.<name>`, `capability.feature.<name>`).
- `options.schema` `app_id`: `description_key` `output.opensrp.option.app_id`; the schema is generated from the `OpenSRPOptions` model the strategy reads `outputs.opensrp` through (same schema).

## 1.2.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): the texts OpenSRPStrategy inherits from FHIRStrategy (same keys as `@tricc/capabilities-fhir` 1.3.0), listed in full. `add` / `remove` are now generated from the strategy, unchanged.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `opensrp`, the tricc.yaml `outputs.opensrp` block OpenSRPStrategy reads, with `app_id` (an id, a comma-separated list or a list of them, default `cdss`). The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what OpenSRPStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
