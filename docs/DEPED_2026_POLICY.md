# Verified transmutation activation — 17 November 2026

The user authorized activation of the verified applicable policy while retaining historical grades. A new immutable policy version was activated; existing gradebooks were **not** reassigned or recalculated.

## Source and scope

- [DepEd Order No. 015, s. 2026 — official publication](https://www.deped.gov.ph/2026/06/04/june-4-2026-do-015-s-2026-revised-guidelines-on-classroom-assessment-grading-system-and-awards-and-recognition-for-the-k-to-12-basic-education-program/).
- [Official signed PDF address](https://www.deped.gov.ph/wp-content/uploads/DO_s2026_015r.pdf). The central download returned HTTP 403 during inspection; the signed PDF was obtained from a [school-hosted mirror](https://alapan1es.com/wp-content/uploads/2023/02/DO_s2026_015r.pdf).
- Signed PDF SHA-256: `fe166a6f217d91b0d4e1e9eeb4d7974701823436799cd161f07ea9fd69b16aa9`.
- Annex D, Table 4, printed page 37 / PDF page 40: visually inspected because the signed PDF is scanned.
- Printed page 36 / PDF page 39 identifies the adjusted table's SY **2026–2027** transition scope. It must not silently become the default for SY 2027–2028.
- The implemented numeric policy is limited to **Grades 4–10**; Kindergarten keeps descriptive assessment. Other grade levels/years need a separately configured appropriate policy.

Policy name: **DepEd DO 015 s.2026 — SY 2026-2027 Grades 4-10**, current database ID **3**. Migration `0020_grading_policy_scope` adds scope metadata to the existing policy table, not a duplicate grades table.

## Component configuration

The verified policy version uses 20/50/30 for mapped core profiles and 20/60/20 for the mapped MAPEH/EPP/TLE skills profile. This supersedes the old all-subject override only when a class record uses this new policy version. Old custom versions retain their prior values.

This activation verifies the component-profile totals and numeric transmutation, **not complete implementation of every provision of DO 015**. In particular, the existing Examination aggregate has not been redesigned into separate ST1/ST2/TE assessments with the order's 30/30/40 examination subcomponent treatment. GMRC/VE domain-specific detail is also outside this activation. Confirm the school's examination structure before describing the entire gradebook as fully compliant. The ML research presentation uses explicit Initial Grade proxies and does not depend on claiming that compliance.

## Adjusted conversion table

Each minimum is inclusive; the next minimum starts the next grade band. Initial Grades use the existing two-decimal, half-up computation before conversion.

| Minimum Initial Grade | Transmuted grade | Minimum Initial Grade | Transmuted grade |
| ---: | ---: | ---: | ---: |
| 0.00 | 60 | 81.80 | 85 |
| 4.68 | 61 | 82.98 | 86 |
| 9.35 | 62 | 84.16 | 87 |
| 14.01 | 63 | 85.34 | 88 |
| 18.68 | 64 | 86.52 | 89 |
| 23.35 | 65 | 87.70 | 90 |
| 28.01 | 66 | 88.88 | 91 |
| 32.68 | 67 | 90.06 | 92 |
| 37.34 | 68 | 91.24 | 93 |
| 42.01 | 69 | 92.42 | 94 |
| 46.67 | 70 | 93.60 | 95 |
| 51.34 | 71 | 94.78 | 96 |
| 56.01 | 72 | 95.96 | 97 |
| 60.67 | 73 | 97.14 | 98 |
| 65.34 | 74 | 98.32 | 99 |
| **70.00** | **75** | **99.50** | **100** |
| 71.18 | 76 | | |
| 72.36 | 77 | | |
| 73.54 | 78 | | |
| 74.72 | 79 | | |
| 75.90 | 80 | | |
| 77.08 | 81 | | |
| 78.26 | 82 | | |
| 79.44 | 83 | | |
| 80.62 | 84 | | |

Boundary checks include 69.99 → 74, 70.00 → 75, 85.80 → 88, 99.49 → 99 and 99.50 → 100. Missing assessment scores remain incomplete, never a finalized failing grade.

## Existing class records

Historical books retain their existing policy ID and saved results. Teachers may use the existing **Policy, archived entries and history → Apply confirmed policy** workflow to make an intentional, audited change after reviewing the school year/grade scope; a finalized record must first be reopened through its normal workflow. This is not performed automatically as part of migration or activation. Unsupported years/grades produce an actionable form error rather than silently applying the transition table.
