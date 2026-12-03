# WHO growth standard tables built into TRICC

`Zscore(table, sex, x, value)` / `Izscore(…)` read these LMS tables when the project defines no
decision table of that id (a project `tables/<id>.yaml` with the same id wins). Each file holds
`{y, l, m, s}` points per sex; `registry.py` turns consecutive points into `[y, next y)` rows
(sex `'male'` / `'female'`).

| Id (aliases) | File | Table | x | Points per sex |
|---|---|---|---|---|
| `wfa` | `wfa.json` | weight-for-age | age in days | 135 |
| `wfl` | `wfl.json` | weight-for-length | length in cm, 45–110 by 0.1 | 651 |
| `wfh` | `wfh.json` | weight-for-height | height in cm, 65–120 by 0.1 | 551 |
| `lhfa` (`lfa`, `hfa`) | `lhfa.json` | length/height-for-age | age in days | 130 |
| `bfa` (`bmi`) | `bfa.json` | BMI-for-age | age in days | 130 |
| `hcfa` | `hcfa.json` | head circumference-for-age | age in days | 130 |
| `acfa` | `acfa.json` | arm circumference-for-age | age in days, from 91 | 69 |
| `tsfa` | `tsfa.json` | triceps skinfold-for-age | age in days, from 91 | 69 |
| `ssfa` | `ssfa.json` | subscapular skinfold-for-age | age in days, from 91 | 69 |

**Source.** WHO Child Growth Standards (WHO Multicentre Growth Reference Study Group, 2006),
the LMS parameters of the WHO Anthro reference files (`weianthro`, `wflanthro`, `wfhanthro`,
`lenanthro`, `bmianthro`, `hcanthro`, `acanthro`, `tsanthro`, `ssanthro`). `wfa.json` was taken
from the WHO SMART guidelines anthro CQL `WeightForAge.cql` v1.0.4; the other files from the
same CQL library set (`WeightForLength.cql`, `WeightForHeight.cql`, `LengthForAge.cql`,
`BMIForAge.cql`, `HeadCircumferenceForAge.cql`, `ArmCircumferenceForAge.cql`,
`tricepsSkinfoldForAge.cql`, `subscapularSkinfoldForAge.cql`, v1.0.0), values copied unchanged.
`wfl` and `wfh` are identical to the CHT extension libraries `wfl.js` / `wfh.js` used by the
Global almanach content, where they are present (its `wfh.js` lacks 42 female points).

**Origin and licence.** The tables were prepared by @delcroip from the WHO Anthro R package
(https://github.com/WorldHealthOrganization/anthro, WHO Child Growth Standards 2006), with WHO approval
for their use in the scope of EMCARE. Age-based tables use days up to 60 days, then weeks for the
first months, then months.

The WHO Anthro package is licensed GPL-3, so these data files are distributed under **GPL-3.0**,
as a separate work alongside TRICC's MPL-2.0 code (MPL-2.0 §3.3 allows this combination). The growth
standards themselves are © World Health Organization; ask WHO before reusing them outside EMCARE.

School-age tables (WHO 2007 reference, 5–19 years: BMI-for-age, height-for-age, weight-for-age to
10 years) could be added from WHO AnthroPlus (https://github.com/WorldHealthOrganization/anthroplus,
GPL-3 as well, `data-raw/growthstandards`).
