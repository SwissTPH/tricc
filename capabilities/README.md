# Output capability statements

One npm package per output strategy (feature/20261125-output-capabilities.md), each with its
own version, `CHANGELOG.md` and `statement.json`, checked by `statement.schema.json` (a copy
is part of `@tricc/lang`, in `tricc_oo/lang/`, which tricc_oo reads).

| Package                            | Strategy               | Extends                       |
| ---------------------------------- | ---------------------- | ----------------------------- |
| `@tricc/capabilities-xlsform`      | `XLSFormStrategy`      |                               |
| `@tricc/capabilities-xlsform-cdss` | `XLSFormCDSSStrategy`  | `-xlsform`                    |
| `@tricc/capabilities-xlsform-cht`  | `XLSFormCHTStrategy`   | `-xlsform-cdss`               |
| `@tricc/capabilities-xlsform-cht-hf` | `XLSFormCHTHFStrategy` | `-xlsform-cht`              |
| `@tricc/capabilities-fhir`         | `FHIRStrategy`         |                               |
| `@tricc/capabilities-opensrp`      | `OpenSRPStrategy`      | `-fhir`                       |
| `@tricc/capabilities-html`         | `HTMLStrategy`         |                               |
| `@tricc/capabilities-openmrs`      | `OpenMRSStrategy`      |                               |
| `@tricc/capabilities-dhis2`        | `DHIS2Strategy`        |                               |

`data_types` are declared, not probed. `HTMLStrategy` cannot be instantiated (abstract
`validate`); its statement describes its writer all the same.

A statement names `TriccOperator` operators with the contexts where the output writes them
(`form`; FHIR: `inline` = FHIRPath, `library` = CQL), catalogue functions
(`tricc_oo/lang/functions.json`), retrieval and prefill contexts, data types, features and
limits. A child (`extends`) lists only what it `add`s and `remove`s; `package.json` depends on
the parent with the same range.

`tests/test_output_capabilities.py` feeds every operator, catalogue function and retrieval
context to each strategy's writer: the statements cannot drift from the code. Bump a package's
version (and its `CHANGELOG.md`) on any change to its statement.

Publishing: `.github/workflows/publish-capabilities.yml` publishes every package whose version is
not on npmjs yet, parents first, on a push to `develop` that touches `capabilities/` (or by hand,
with a dry-run option). The same workflow publishes `@tricc/lang` (`tricc_oo/lang/`) and
`@tricc/test-data` (`tests/package.json`). On a pull request, `.github/workflows/npm-packages.yml`
(`scripts/check-npm-packages.mjs`) fails when a packed file changes without a version bump. It uses npm trusted publishing: no token, provenance added by npm. A new
package needs a first manual `npm publish --access public` by a `tricc` org member, then
`npm trust github <name> --repo SwissTPH/tricc --file publish-capabilities.yml --allow-publish`.
