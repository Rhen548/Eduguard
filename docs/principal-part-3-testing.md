# Part 3: Lesson Plan Monitoring walkthrough

Use the existing Principal account for schedules/reviews and existing Teacher **juan01** for uploads/revisions. Passwords and original school submissions are unchanged. DEMO documents and historical missing schedules are illustrative test records, not actual staff compliance evidence.

## Prepared records

Principal > **Lesson Plans** > **Submission schedules**:

- **DEMO LP - Teacher upload practice**: future deadline, no upload yet; Pending until the deadline.
- **DEMO LP - Principal review practice**: future deadline with one saved **DEMO - Fractions lesson plan** Word submission; ready for review.
- **DEMO LP - Missing submission example**: historical past deadline with no submission; Missing. This past-date example is created only by the explicit demo helper. The normal Create schedule form still requires a future deadline.

Files in the project `docs` folder:
- `DEMO-lesson-plan-v1.docx`: original example.
- `DEMO-lesson-plan-v2.docx`: revised example with measurable criteria and extra practice.

The loader reuses existing DEMO entries, retains edits and does not reset teacher feedback, documents, statuses or deadlines. On a later date, a pending demo can naturally become missing; update its deadline through the audited Edit schedule workflow when appropriate.

## Test 1: Principal requests a revision

1. Principal: **Lesson Plans** > **Submission schedules**.
2. In the search field type `DEMO LP - Principal review practice`, then **Search**.
3. Click **View schedule** > **View submission**.
4. Click **Download current file** to verify the document is accessible.
5. Click **Review / update status**.
6. Select **Status: Needs Revision**.
7. In **Review comments**, enter `DEMO review: add a measurable success criterion and differentiated practice.`
8. Click **Save review**. Expect Needs Revision, saved comments and review history. Selecting Needs Revision without comments must be rejected.

## Test 2: Teacher uploads the revised document

1. **Logout**, then sign in as **juan01**, using its existing password.
2. **Lesson Plans**: search `DEMO - Fractions lesson plan` and open **Details**.
3. Click **Submit revised file**.
4. In **Revised lesson plan**, choose `docs/DEMO-lesson-plan-v2.docx` from this project folder.
5. Click **Submit revised file**.
6. Expect version **2**, status **Submitted**, and a new latest-submission timestamp. Original submission time stays unchanged, and version 1 remains downloadable.
7. A different Teacher, ICT or Guidance account must not be able to revise this file. A revised file is allowed only when Needs Revision and current class/schedule access permit it.

## Test 3: Principal approves version 2

1. Sign back in as Principal.
2. **Lesson Plans** > find the same DEMO plan > **Details** > **Review / update status**.
3. Select **Approved**. Comments: `DEMO review: revised objectives and assessment criteria checked.`
4. Click **Save review**. Expect Approved, version 2, retained old review comments/history, and both document versions still available.
5. Refresh: Approved persists. Approval must be rejected if the actual submitted document is unavailable. A stale review tab cannot overwrite a more recent revision/review.

## Test 4: Teacher submits a new plan

1. Teacher **juan01**: **Lesson Plans** > **Submission schedules**.
2. Find **DEMO LP - Teacher upload practice**, then **View schedule** > **Submit lesson plan**.
3. Use Title `DEMO - Equivalent Fractions Week 1`, the linked Mathematics/DEMO class schedule, and choose `docs/DEMO-lesson-plan-v1.docx`.
4. Click **Submit lesson plan**. The submission must appear in that schedule and Principal monitoring. It is On Time if uploaded before the displayed deadline.
5. Reopening the same assignment goes to the saved submission; it must not create duplicate submissions for one Teacher/schedule assignment.

## Test 5: Missing, late and reports

1. Principal > **Lesson Plans** > **Submission schedules**.
2. Search `DEMO LP`, select **Timing: Missing / overdue**, then **Search**. Initially the historical DEMO missing example should match.
3. Click **Export monitoring CSV**. The rows must match the selected filters and include schedule, year, class, deadline, Teacher, timing, first/latest upload, version, review status and comments.
4. **Print current page** prints the displayed page. The filtered monitoring CSV includes all matching schedules/assignments, beyond the current page. Each **View schedule > Export CSV** remains available for that individual schedule.
5. Optional: Teacher **juan01** uploads a document to the historical missing example. Its timing becomes **Late**, not On Time. The real first upload time is retained; a later revision does not reset that timing.
6. Cancelled schedules and removed assignments are excluded from active Missing/Pending/Late timing filters. Their existing files and history remain accessible.

## Test 6: Create a schedule yourself

Principal > **Lesson Plans** > **Submission schedules** > **Create schedule**:

| Field | Sample input |
| --- | --- |
| Title | DEMO LP - Manual Mathematics Week 2 |
| Section | Grade 7 - DEMO - Principal Walkthrough (2026-2027) |
| Subject | Mathematics |
| Week / date range | DEMO Week 2 |
| Deadline (Philippine time) | A future date, with time 17:00 (5 PM) |
| Teachers | Existing Teacher juan01 / Juan Dela Cruz |

Click **Publish schedule**. The selected Teacher sees the assignment. Past dates, missing time, unassigned Teachers and stale schedule edits are rejected. Edit/cancel require reasons and retain schedule history. Do not change actual school schedules to simulate missing records; use the labeled DEMO examples.
