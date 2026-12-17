# @tricc/test-data changelog

Bump `version` in `package.json` on any change to a file the package ships (its `files` list);
CI fails a pull request that changes one without a bump (`scripts/check-npm-packages.mjs`).

## 1.1.0 (2026-12-17)

- `data/output_options_vectors.json` (new): (statements, `outputs` block, interventions, expected codes)
  for the output options check (feature/20261217-output-options.md, SwissTPH/tricc#197), run by
  tricc_oo with `jsonschema` and by DrawTRICC with `ajv`.

## 1.0.0 (2026-12-04)

- First release, from tricc `develop`: `data/projects/calculate_functions/`,
  `data/projects/capabilities/`, `data/retrieval_cql_vectors.json`,
  `data/decision_tables/{tables,units}.json`, `data/decision_tables/drugs.cjs`,
  `text/fixtures/*.json`.
