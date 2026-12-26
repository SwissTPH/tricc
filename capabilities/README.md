# Output capability statements

One npm package per output strategy (feature/20261125-output-capabilities.md), each with its
own version, `CHANGELOG.md` and `statement.json`, checked by `statement.schema.json` (a copy
is part of `@tricc/lang`, in `tricc_oo/lang/`, which tricc_oo reads).

| Package                            | Strategy               | Extends                       | `options.key` |
| ---------------------------------- | ---------------------- | ----------------------------- | ------------- |
| `@tricc/capabilities-xlsform`      | `XLSFormStrategy`      |                               | `xlsform`     |
| `@tricc/capabilities-xlsform-cdss` | `XLSFormCDSSStrategy`  | `-xlsform`                    | `cdss`        |
| `@tricc/capabilities-xlsform-cht`  | `XLSFormCHTStrategy`   | `-xlsform-cdss`               | `cht`         |
| `@tricc/capabilities-xlsform-cht-hf` | `XLSFormCHTHFStrategy` | `-xlsform-cht`              | `cht_hf`      |
| `@tricc/capabilities-fhir`         | `FHIRStrategy`         |                               | `fhir`        |
| `@tricc/capabilities-opensrp`      | `OpenSRPStrategy`      | `-fhir`                       | `opensrp` (`app_id`) |
| `@tricc/capabilities-html`         | `HTMLStrategy`         |                               | `html`        |
| `@tricc/capabilities-openmrs`      | `OpenMRSStrategy`      |                               | `openmrs`     |
| `@tricc/capabilities-dhis2`        | `DHIS2Strategy`        |                               | `dhis2`       |

`options` (feature/20261217-output-options.md) names the `tricc.yaml` `outputs.<key>` block the
strategy reads and gives its JSON Schema (`description` and `default` on each property). The
options every output has (`interventions`) live once in `statement.schema.json`
`$defs.output_options` and are merged in; a statement does not repeat them. A child's `options`
replace its parent's as a whole, so each output reads its own block.

`data_types` are declared, not probed. `HTMLStrategy` cannot be instantiated (abstract
`validate`); its statement describes its writer all the same.

A statement names `TriccOperator` operators with the contexts where the output writes them
(`form`; FHIR: `inline` = FHIRPath, `library` = CQL), catalogue functions
(`tricc_oo/lang/functions.json`), retrieval and prefill contexts, data types, features and
limits. A child (`extends`) lists only what it `add`s and `remove`s; `package.json` depends on
the parent with the same range.

`operators` and `functions` (for a child: their `add` / `remove`) and `function_docs` are generated
from the strategies by `scripts/gen-capabilities.py` (feature/20261226-function-registry.md): a writer
registers its operator with `@implements(TriccOperator.X, context=…, doc=…)`, the functions follow from
the catalogue, and `doc` texts become `function_docs` (`[{key, functions}]`, the output's own texts,
English in `@tricc/lang` `texts/en.json`; identical texts share the first output's key). The script also
writes the copies tricc_oo ships (`tricc_oo/data/capabilities/`); `--check` fails when a file is stale
(CI `lang-drift`). The other fields are still written by hand. `tests/test_output_capabilities.py`
feeds every registered writer to its strategy and probes the retrieval contexts. Bump a package's
version (and its `CHANGELOG.md`) on any change to its statement.

Publishing: `.github/workflows/publish-capabilities.yml` publishes every package whose version is
not on npmjs yet, parents first, on a push to `develop` that touches `capabilities/` (or by hand,
with a dry-run option). The same workflow publishes `@tricc/lang` (`tricc_oo/lang/`) and
`@tricc/test-data` (`tests/package.json`). On a pull request, `.github/workflows/npm-packages.yml`
(`scripts/check-npm-packages.mjs`) fails when a packed file changes without a version bump. It uses npm trusted publishing: no token, provenance added by npm. A new
package needs a first manual `npm publish --access public` by a `tricc` org member, then
`npm trust github <name> --repo SwissTPH/tricc --file publish-capabilities.yml --allow-publish`.
