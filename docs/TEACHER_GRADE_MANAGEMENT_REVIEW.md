# Teacher Grade Management review ? 15 November 2026

## Changes

- Tab navigation retains the current roster page when the same record is selected. Changing the record starts on its first page.
- Load Record, pagination, and assessment/create/archive/restore navigation save pending score/submission changes first. Failed saves keep the edits and prevent navigation.
- Clearing or changing filters cannot leave the previous class's scores displayed beneath a different selection. Choose the intended values and use Load Record.
- Save confirmation is checked before discarding browser edits. An incomplete/malformed server response is treated as unconfirmed, retaining edits.
- Manual Save Record requires the displayed recording/correction note. Automatic navigation saves receive an accurate audit note when none was entered.
- Individual score sheets and assessment forms warn before leaving with unsaved changes.
- Legacy periods no longer offer Create & Save Record for a new subject record that the backend would reject. Saved legacy records remain accessible.
- Assessment detail sheets use Examination for the configured Grades 4-10 policy, consistently with the main workspace.
- Archive confirmation also warns about saved submission tracking, even if no raw score exists. Archive and restore retain both scores and submission metadata.
- Kindergarten submission-status payloads return a validation error rather than silently discarding that data; descriptive assessment remains separate.
- API validation messages are readable without Python list formatting.

## UI

The three existing blue tabs and existing controls are retained. Teacher-only styling improves filter layout, field sizes, spacing, subtle borders, assessment group headers, table readability, and the loaded-record context/status. Student names stay visible when scrolling the class record horizontally. Desktop assessment fields use two columns; narrower screens use one. No modules outside Grade Management were redesigned.

## Quick test using the existing demonstration record

1. Sign in as the assigned Teacher **juan01**.
2. Click **Grade Management**, then press **Ctrl + F5** to load the updated styles and scripts.
3. Open **DEMO-MATH ? Mathematics** for **Grade 7 - DEMO - Principal Walkthrough**. The saved **1st Quarter** record is retained as legacy history.
4. For one demo learner, the sample **Written Work 18/20**, **Performance Task 45/50**, and **Examination 40/50** computes **Initial Grade 87.00** with the configured 20/50/30 weights.
5. Change Written Work to **19**. Fill **Recording / correction note** with **Checked Quiz 1 paper.** Click **Save Record**. Expected Initial Grade: **88.00**.
6. Click **Grade Computation** and then **Grade Reports**. The same saved result must appear. Refresh the page to check persistence.
7. Try **-1** or **21** for a score whose maximum is **20**. Saving and automatic tab navigation must be blocked; the invalid score must not be stored.
8. Open **Unknown / not reviewed** below a score. Choose **Submitted** and enter **2026-11-13** for the existing assessment dated 13 November. Click **Save Record** after entering a correction note. A missing actual date must be rejected; changing the submission status alone must not change a score.
9. Change a valid score and click another grade tab, **Load Record**, **Edit**, or **Next** (when more than 30 students exist). Changes should save before navigation. In a genuine network/version error, the browser stays on the record and retains the edits; review the error and reload carefully before retrying a stale edit.
10. Click **Print Class Record** or **Export Grades**. For period history, use **Grade Reports** and its print/CSV controls. Missing grades remain unavailable, not failing grades.

You may restore the original demonstration inputs after testing: **18**, **45**, **40** (maximums **20**, **50**, **50**), then **Save Record**.

## Test with a new term record

1. In **Grade Management**, select **2026-2027**, **Grade 7**, **Grade 7 - DEMO - Principal Walkthrough**, **DEMO-MATH ? Mathematics**, and **Term 2**.
2. Click **Load Record**. If no record exists, click **Create & Save Record**.
3. Click **+ Written Work**. Sample: **Term 2 Quiz 1**, maximum **20**, assessment date **2026-11-13**, due date **2026-11-13**. Click **Save**.
4. Add **+ Performance Task** with maximum **50** and **+ Examination** with maximum **50**, using valid dates within the selected term.
5. Enter **18**, **45**, **40** for one learner, add a correction note, and click **Save Record**. Expected Initial Grade: **87.00**.
6. In **Grade Computation**, verify the breakdown. In **Grade Reports**, verify three term columns and the same saved Initial Grade. **Print Term Report / Save as PDF** and **Export Term Report CSV** must use the same student IDs and results.
7. Edit the Written Work maximum to **40** using **Edit**. After saving, the same raw scores compute **78.00**. Restore the maximum to **20** to return to **87.00**.
8. **Remove** requires confirmation and preserves the original records. **Policy, archived entries and history ? Restore** restores archived entries and scores.

Term/Quarter grades remain pending until the school's applicable transmutation table is confirmed and configured. Pending or incomplete results cannot be finalized as numeric grades. The review does not invent a transmutation policy or change the confirmed 20/50/30 weights.

## Verification scope

Backend regression tests use an isolated in-memory SQLite database and cover teacher ownership, Principal read-only access, roster identity, score validation, submission dates, concurrency, recalculation, finalization restrictions, archive/restore, CSV, and print views. Actual MySQL pages were rendered read-only to check the existing records and queries.

Browser checks use local rendered snapshots and an in-memory mock save endpoint, including deliberate 409 responses and malformed confirmations. They verify 24 layouts across 1366px, 900px, and 390px, active-tab styling, form structure, autosave navigation, partial-filter behavior, required dates, invalid scores, and navigation guards. These browser saves do not write live grades. Backend tests separately verify persistence and accurate computations against the database.

No database schema migration is required for this review. Existing live student, grade, attendance, lesson, account, and training records are preserved.

Final results: **441 automated tests passed** across apps.academic and apps.accounts. All **24 browser layout checks** and the autosave/validation/navigation workflows passed, with no JavaScript exceptions or unexpected resource errors. Django system and migration-consistency checks passed. Data fingerprints for all **29 live application/account tables** matched the pre-review state, and the frozen ML model hash remained unchanged.

Visual verification screenshots are retained under `docs/ui-previews/teacher-grades/`.
