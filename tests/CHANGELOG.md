# @tricc/test-data changelog

Bump `version` in `package.json` on any change to a file the package ships (its `files` list);
CI fails a pull request that changes one without a bump (`scripts/check-npm-packages.mjs`).

## 1.0.0 (2026-12-04)

- First release, from tricc `develop`: `data/projects/calculate_functions/`,
  `data/projects/capabilities/`, `data/retrieval_cql_vectors.json`,
  `data/decision_tables/{tables,units}.json`, `data/decision_tables/drugs.cjs`,
  `text/fixtures/*.json`.
