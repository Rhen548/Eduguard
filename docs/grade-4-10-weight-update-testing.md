# Grades 4-10: confirmed 20/50/30 computation

All subjects in Grades 4-10 use **Written Works 20%, Performance Tasks 50%, Examination 30%**. Grades 1-3 retain their configured subject weights; Kindergarten remains descriptive. The internal `QA` assessment code is retained to preserve relationships and saved scores; the scoped UI displays Examination.

The change uses a new policy version, not an edit to old policy weights. Existing active-year, non-finalized Grades 4-10 class records are recomputed from their retained raw scores and have their version incremented. Finalized and inactive-school-year records are excluded from the automatic update. New Grades 4-10 class records receive the scoped policy. No transmutation table is introduced or changed.

## Teacher test

1. Sign in as the **assigned Teacher** (for the existing Principal-walkthrough Mathematics DEMO, use existing Teacher `juan01` and its current password).
2. Open **Grade Management**.
3. Select the School Year, Grade Level (4-10), Section, Subject and Grading Period of your editable class record; click **Load Record**.
4. In a test/demo record, use component totals with maximum scores WW=20, PT=50 and Examination=50. If there are multiple assessment columns, their combined component totals must match these examples; adding extra columns changes the totals and expected result. The assessment add buttons should show **+ Written Work**, **+ Performance Task**, **+ Examination**.
5. For a test learner enter WW **18**, PT **45**, Examination **40**. Save using the existing score-save action and recording/correction note.
6. Open **Grade Computation**. Expected breakdown:
   - WW: 18/20 = 90%; weighted = 18.00.
   - PT: 45/50 = 90%; weighted = 45.00.
   - Examination: 40/50 = 80%; weighted = 24.00.
   - **Initial Grade = 87.00**.
7. Switch tabs, refresh, and open **Grade Reports** / the existing print/CSV actions. Saved/recomputed Initial Grades should agree. Quarterly Grade remains Pending where transmutation is pending.
8. Clear one score in a demo row and save: it should be **Incomplete**, not automatically zero/failing. A recorded zero remains a valid score.

## Principal review

Open **Grade Management**, choose the same filters and **Load Record**, then **Grade Computation**. The Principal can inspect the new weights and results; existing teacher-only score-editing permissions remain.

On the pre-existing demo source scores, Ariana's Initial Grade changes from 90.00 to **88.00**, Benito's from 70.00 to **68.00**, and the incomplete learner stays incomplete. These differ from the 87.00 example because Ariana has 19/20 WW rather than 18/20.

## Teacher and Principal regression checks

- In the Teacher's loaded record, expand **Policy, archived entries and history**, then click **Correct subject group**. The form shows this record's actual component weights. Subject category choices no longer display legacy percentages or offer Kindergarten for a numeric class. Click **Cancel** if no category correction is needed.
- **Add Assessment** and **Edit Assessment** also show the policy actually retained by the selected record. A historical record that still uses 40/40/20 must continue to say 40/40/20; opening its form does not apply 20/50/30.
- On **Grade Recording**, edit a score in a DEMO record and click **Grade Computation**. Valid edits are saved before switching, and all five selected filters are retained. Invalid scores must block saving/navigation. A stale-record or expired-session error keeps the unsaved edits on the page.
- Check the same record as Principal using **Grade Management** → the same filters → **Load Record** → **Grade Computation** / **Grade Reports**. The Principal sees the saved grades and has no score-editing permission.

The review used an isolated in-memory test database for write tests, read-only page checks against the project database, and JavaScript event checks for tab navigation and unsaved edits. It did not change actual raw scores, attendance, account details, or historical grades.

The versioned-policy update command is idempotent. Its default invocation is a dry-run; `--apply` is the explicit mutation option. No database migration is required. Do not reopen finalized official records merely to test weights; they retain their original policy/history until an authorized correction workflow is used.
