<!-- fix: slug=activity-gate-display-bridge -->

# An activity called after a merge loses the gate of the activity that calls it

| Field             | Value                                                                       |
| ----------------- | --------------------------------------------------------------------------- |
| **Status**        | Implemented                                                                 |
| **Approved**      | 2026-12-09, in conversation                                                 |
| **Branch target** | `fix/activity-gate-display-bridge` → `develop`                              |
| **Scope**         | `visitors/tricc` (`_get_node_expression_uncached`, display calculate read as a previous node) |
| **Related**       | global-almanach #135 (Fever page), `fix/20261202-simplify-operations.md`    |

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH child form built from the #135 drawings: a child with a danger sign and a
measured fever is shown the Fever page (stiff neck, limb, joint, runny nose, all required) on the
emergency path. The drawing only reaches that page from the Signs page, which is skipped with a
danger sign. Harness cases DS-PREC-FEBRILE-OVER-VERY-SEVERE, FE-VSFD-WINS-OVER-VERY-SEVERE-DISEASE
and FE-DANGER-SIGN-FEVER-PAGE-SKIPPED stop on that page.

| Form | `gcalc_che_start_fever` |
| ---- | ----------------------- |
| release 2026-11-23 | `number(${gcalc_che_start_signs_2m_p}>=1 and ${CHE_B27_G_DE06}>=1)` |
| develop (3b021ef)  | `number(${CHE_B27_G_DE06}>=1)` |

Ten gates on the Signs page lose `gcalc_che_start_signs_2m_p` the same way (eye, skin, ear, mouth,
diarrhoea, oral fluid test, anaemia, additional clinical questions...). Most still work because
they read a question asked only on the Signs path (`CHE.B10S1.DE05`); Fever reads a calculate
(`CHE.B27.G.DE06`) that has a value with a danger sign too.

### Cause

On the Signs page, "Fever?" is reached from the Diarrhoea goto and from another rhombus, so its
path is a display bridge (`get_bridge_path`). When the Fever activity's gate is built
(`get_overall_exp=True`), the bridge is read as a previous node, in the
`is_prev and TriccNodeDisplayCalculateBase` branch of `_get_node_expression_uncached`. That
branch reads the bridge's expression **inside its own activity** (`get_overall_exp=False`); it is
`true` there, because the Signs gate sits on the group. A static `true` / `false` replaces
`istrue(bridge)`, so the Signs gate disappears from the Fever gate. The bridge calculate itself is
exported as the constant `1`, outside any group, so reading it by name would not help either.

### Expected vs actual

`tests/data/activity_gate_display_bridge.drawio` (Main → Signs when `danger = 0`; on Signs,
"Fever?" after a merge → Fever page):

| Gate | Expected | Actual |
| ---- | -------- | ------ |
| Fever page | `fever` and `danger = 0` (and the merge's paths) | `number(${fever}>=1)` |
| Cough page (plain path) | `danger = 0 and cough > 0` | same (unchanged) |

---

## Part II — Fix

`_get_node_expression_uncached`: when a display bridge's own-activity expression is a static
`true` / `false` and an activity-wide expression is being built (`get_overall_exp`), the bridge
is not replaced by that static; its expression falls through to its previous nodes
(`get_prev_node_expression` with `get_overall_exp`), the way a plain bridge is read. Inside its
own activity, and for every other display calculate, nothing changes.

Global child form (#135 drawings at 74217ba with PR #182), 11 gates change, no other row:
ten Signs-page gates get the Signs gate back
(`${CHE_B27_G_DE01}<1 and not(follow-up) and not(not stabilised)`), and
`gcalc_che_start_measurement` reads the weight page's question instead of its gate (same value:
`CHE_B6_DE08` is only answered when that page is shown).

### Tests

`tests/test_activity_gate_display_bridge.py`: the Fever gate holds `danger = 0` in XLSForm and
CHT (fails before the fix); the Cough gate, on a plain path, is unchanged.
