# Node types: the export contract

One page per node type: how it is drawn, what it means, and what **each output strategy** must
produce for it. When a strategy is added or a node's behaviour changes, the node's page says
what every strategy has to support, and which strategies do not yet.

`tricc-elements.md` is the catalogue of all elements; a node gets a page here once its
behaviour differs between strategies or has rules a new strategy could miss.

| Node type | Page |
|---|---|
| `end` | [end.md](end.md) |
| `not_available` | [not_available.md](not_available.md) |

## Page layout

1. **Authoring**: draw.io and YAML, with examples.
2. **Meaning**: what the clinician sees and what downstream expressions read.
3. **Export contract**: one row per strategy (`XLSFormStrategy`, `XLSFormCHTStrategy`,
   `FHIRStrategy` / `OpenSRPStrategy`, …), *Supported* / *Partial* / *Not yet*.
4. **Tests**: the tests that pin the contract, so a change in one strategy shows up.
5. **History**: the specs (`feature/`, `fix/`) that set the rules.
