# Principal Part 2: School Setup and Student Directory

Completed November 13, 2026. This part improves the existing administrative school setup and Student Directory, not enrollment processing. Existing Teacher/Guidance directory behavior and academic encoding permissions are retained. ICT profiles expose identity/assignment/setup history only; Principal profiles can review saved academic and attendance data.

## What changed

- Principal/ICT directory: server-side name/LRN search, school year, grade, section, status and assignment filters, with pagination.
- Unassigned students have a separate visible view, rather than being silently hidden by the active-year filter.
- View profile opens a permanent Student ID. Principal sees actual saved subject/quarter results, attendance, requirement rosters and setup history. No general average, attendance percentage, failing status or AI risk is invented.
- Setup edit forms use signed record snapshots and database row locks. A stale, missing or cross-record edit token cannot overwrite newer changes.
- Student edits log before/after identity, status and section values in the existing audit table. Detailed history starts with these new edits; missing old history is not fabricated.
- Linked grade classifications, grading-period order/year and graded teaching assignments cannot be silently repurposed. Deactivate an old teaching assignment and create a separate one when necessary.
- Quarter order is 1-4; confirmed dated quarters cannot overlap. School-year dates cannot exclude saved assessment or attendance dates, even if quarter dates are blank.
- Setup CSV exports follow the same search as the record list. The CSV contains full LRN digits; Excel may require importing the LRN column as Text.

## DEMO records ready in your actual project database

| Item | Value |
| --- | --- |
| Existing academic demo learner | Ariana DEMO Learner, LRN `999999980001`, Student ID 4 |
| Ariana's saved Initial Grade | `90.00` after your Part 1 manual test |
| New unassigned learner | Dario DEMO Learner, LRN `999999980004`, Student ID 7 |
| Dario profile | `/students/7/` |
| Practice section | Grade 7 - **DEMO - Assignment Practice (2026-2027)** |
| Original demo section | Grade 7 - **DEMO - Principal Walkthrough (2026-2027)** |
| Existing Teacher for the demo section | `juan01`, using its existing password |

The Part 2 loader added only one student and one section, with creation audit entries. It did not move Ariana, change grades, change passwords, activate another year, or duplicate enrollment/grade tables. These are fictional demonstration learners, not official school records.

## Test 1: Principal Student Profile uses saved records

1. Sign in using your existing Principal account. Press **Ctrl+F5**.
2. Click **Students** in the left menu.
3. In **Search name or LRN**, enter `999999980001`. Leave **School year** at `2026-2027` and **Assignment** at `Assigned students`.
4. Click **Search**.
5. On Ariana's row, click **View profile**.
6. Verify Student ID **4**, full LRN **999999980001**, and the correct current DEMO section.
7. Under **Saved academic records**, expect Initial Grade **90.00**, Quarterly Grade **Pending**, and the original subject/quarter. These values come from the same saved record as Grade Management.
8. Review **Saved attendance history**, **Requirement history** and **Identity and section assignment history**. Empty sections say that no records are available; they do not imply an absence or failing grade.
9. **View class record**, **View scan history**, and **View roster** open the corresponding existing modules.

## Test 2: Assign the new student yourself

1. Click **Students** in the left menu.
2. Click the card **Unassigned students - school-wide**. It initially shows **1**, unless you already have other unassigned records or have completed this test.
3. Find **DEMO Learner, Dario**, LRN `999999980004`, and click **View profile**.
4. Click **Edit student record**.
5. Keep LRN and names unchanged. In **Section**, select **Grade 7 - DEMO - Assignment Practice (2026-2027)**. Keep **Status** as **Active**. Birth date may remain blank.
6. Click **Save changes**. The system returns to **Student Records**.
7. In **Search records**, type `Dario`, then click **Search**.
8. On Dario's row, click **View profile**.
9. Verify current section **DEMO - Assignment Practice**, unchanged Student ID **7** and unchanged LRN.
10. Scroll to **Identity and section assignment history**. A new entry must show **Unassigned -> Grade 7 - DEMO - Assignment Practice (2026-2027)**, with your Principal account and timestamp.

Expected: Dario leaves the Unassigned view and appears in the assigned directory for 2026-2027. Dario has no grades yet; **No saved academic results** is the correct output. Old gradebook/requirement rosters do not automatically acquire new students just because the current section changes.

## Test 3: Update a profile field and verify persistence

1. In Dario's profile, click **Edit student record**.
2. For this fictional DEMO learner, enter **Birth date: 2013-06-15**. Keep the other values unchanged.
3. Click **Save changes**.
4. Find Dario again using **Search records** and click **View profile**.
5. Expect **Jun 15, 2013** and a birth-date change in the history. Refresh the page; the value must remain.

Use actual verified identity data when editing real students. LRN corrections retain Student.pk and linked records; do not create a second student just to change a section.

## Test 4: Duplicate LRN validation

1. Click **Students** > **Manage student records**.
2. Click **Add student record**.
3. Enter LRN `999999980004`, First name `Duplicate`, Last name `DEMO Test`, Status `Active`, and the DEMO practice section.
4. Click **Save record**.
5. Expect an LRN duplication error. No second Dario/student row should be created. Click **Cancel** afterward.

A birth date in the future must also be rejected. LRN must be exactly 12 ASCII digits; leading zeroes are preserved in the database and profile.

## Test 5: Stale edit protection

1. Open Dario's **Edit student record** page in two browser tabs before saving either one.
2. In the first tab set **Middle name: Test A**, then click **Save changes**.
3. In the second, older tab enter **Middle name: Test B**, then click **Save changes**.
4. Expect a warning that the record changed and must be reloaded. It must not overwrite Test A.
5. Return to Dario's profile and verify **Test A**, with the successful edit recorded in history.

Existing edit tabs opened before this software update must be reloaded because they do not contain the new signed edit version.

## School setup navigation and input rules

As Principal: **Dashboard** > **Open advanced controls**. Under **School setup and encoding**, choose the relevant **Manage ...** button. The ICT account can also use its existing School Setup controls.

- **Manage grade levels**: Kindergarten order 0; Elementary 1-6; Junior High School 7-10. A grade level with linked sections cannot change order/department; a name correction can still be saved and audited.
- **Manage class sections**: assign the adviser using the **Adviser** field. New advisers must come from eligible active Teacher accounts. A section with linked students/grades/attendance cannot be moved to another grade/year.
- **Manage teacher assignments**: **Add teacher assignment**. Example: Teacher `juan01` (display name Juan Dela Cruz), Subject `DEMO-MATH - Mathematics`, Section `DEMO - Assignment Practice`, **Is active** checked, then **Save record**. An exact duplicate teacher/subject/section is rejected. Advisership grants section monitoring, while a subject assignment is required for gradebook encoding.
- **Manage grading periods**: order 1-4, matching school year. Enter dates only after the school confirms them. Existing periods with gradebooks cannot change quarter order/year. Do not invent quarter dates just to populate the form.
- **Manage school years**: saving a year does not activate it. **Activate** deliberately changes the active year and Teacher current-year access. Do not activate a test year during this walkthrough.
- List **Search** and **Export CSV** use the same search selection; export includes all matching rows, not only the current page.

For a learner added later to a graded section, the assigned Teacher can use **Grade Management > Add Student** to explicitly add the eligible learner to the saved class roster. Existing requirement rosters are historical snapshots; creating a new requirement captures its current eligible students. Do not assume that old records are rewritten after an assignment change.

## Verification and next part

- 404 automated regression tests passed after the final Part 2 review, in an isolated database.
- 32 responsive browser checks passed, including actual form submissions, identity corrections, transfer history, stale edits, duplicate LRNs, leading-zero identity and ICT restrictions.
- Existing records in 29 business models were fingerprinted before/after the additive Part 2 DEMO loader; original values and credentials were unchanged.
- No schema migration or new business table was required.

Part 2 is ready for your manual acceptance test. The next planned part is **Lesson Plan Monitoring**: schedule, Teacher submission, Principal review, requested revision, resubmission, approval, missing/overdue tracking and reports. The Principal role as a whole is still in progress.

## Final Part 2 review fixes

- Saving an unchanged setup record now returns **No changes to save** without changing the Student timestamp or creating a misleading history entry. Open Dario's **View profile > Edit student record**, leave all fields unchanged and click **Save changes** to check this behavior.
- Partial quarter dates are checked against known dates of other quarters. A start-only or end-only date inside an existing dated quarter is rejected. Non-overlapping partial dates remain allowed; missing school calendar dates are not invented.
- Kindergarten Student Profile records display **Not applicable** in numeric Initial/Quarterly Grade columns. Descriptive assessment status and the linked class record remain available.
- Malformed older audit payloads no longer crash the Student Profile. Their audit entry remains; the UI explains when detailed prior values are unavailable. Older known no-change entries are labeled accordingly, rather than claiming that their details were lost.
- Unassigned/all-assignment directory views explicitly explain that unassigned learners have no school year and are independent of the chosen year. Grade/section filters still apply only to assigned learners.

Verification: 16 additional browser checks covered these fixes. A further 28 read-only checks against the actual database passed, including role restrictions, invalid filters, Dario's saved June 15 birth date and practice section, and Ariana's saved 90.00 Initial Grade. These checks did not change actual student or academic data. No migration was required.
