# Principal Part 1: dashboard, permissions and truthful module availability

Completed November 13, 2026. This part covers Principal dashboard summaries, consistent summary/report filters, navigation and notices, permission regression checks, and removal of fictional Principal Early Warning/Intervention displays. It does not complete Late/Absent classification, SMS, model inference, intervention persistence, or school transmutation-policy adoption.

## Already displayed in your project database

The existing school records, user roles, passwords, active school year and grading policy were retained. New walkthrough records are marked DEMO; these are fictional learners stored in the database for testing, not actual school results.

- School year: **2026-2027**.
- Grade: **Grade 7**.
- Section: **DEMO - Principal Walkthrough**.
- Subject: **DEMO-MATH / Mathematics**.
- Period: **1st Quarter**.
- Assigned existing Teacher username: **juan01**. Use its existing password; none was generated or changed.
- Detailed class record: `/grades/1/`.
- Learning requirement: **DEMO - Mathematics Activity**, `/requirements/1/`.

| DEMO learner | LRN | Written Work /20 | Performance Task /50 | Quarterly Assessment /50 | Initial Grade | Requirement |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Ariana DEMO Learner | 999999980001 | 18 | 45 | 40 | 88.00 | Submitted |
| Benito DEMO Learner | 999999980002 | 15 | 35 | 30 | 70.00 | Missing |
| Clara DEMO Learner | 999999980003 | 12 | blank | blank | Incomplete | Pending |

Quarterly Grades remain Pending. No record is finalized and no pass/fail or AI risk is invented.

Two demonstration attendance records were added for **November 13, 2026, Philippine time**: Ariana has time-in/time-out; Benito has time-in only. Clara has no scan record and is **Not recorded**, not Absent. These are labeled walkthrough entries, not actual QR scans performed by school staff.

Demo records contribute **one gradebook, two complete Initial Grade results, one incomplete result, zero finalized Quarterly Grade results, one learning requirement and one record of each requirement status**. Whole-school totals also include your original records; do not expect every total to equal only the demo data.

## 1. Principal dashboard and report consistency

1. Sign in using your existing Principal account and press Ctrl+F5.
2. Open Dashboard. Select School Year **2026-2027**, Attendance date **2026-11-13**, and **Load summary**.
3. Verify the DEMO notice, saved attendance/grade cards, module readiness, and original school data. Clicking a card opens its connected module. AI/intervention statuses must say Pending instead of showing fictional risk/case counts.
4. Open Reports from the dashboard header. The selected year/date should remain selected. Export summary CSV and compare its values and scope against the displayed report. Print summary; the print dialog also supports Save as PDF.
5. Change only the attendance date to another past date. Attendance totals change; school-year academic totals remain school-year totals. Invalid dates or years show errors and cannot export misleading zero totals.
6. Check Learning Materials, Lesson Plans, Requirements, Attendance, Grade Management, Administrator Accounts, Activity Log and Advanced Administration links. Login/OTP and existing technical recovery controls retain their current behavior.

## 2. Enter a score yourself and view it as Principal

1. Sign out; sign in as **juan01** using its existing password.
2. Grade Management: select **2026-2027 / Grade 7 / DEMO - Principal Walkthrough / DEMO-MATH / 1st Quarter**, then Load Record.
3. Change Ariana's WW score from **18 to 19**, keeping maximum **20**. Recording note: `DEMO test: corrected Ariana WW score after checking the paper.`
4. Save Record, or click Grade Computation to save valid edits before switching tabs.
5. Expect Initial Grade **90.00**: WW 38 + PT 36 + QA 16. Quarterly Grade remains Pending.
6. Return using the Principal account, open the same gradebook, and verify 90.00 in computation/reports. The count of complete Initial Grade records stays the same because you changed a value, not the number of complete records.
7. Try **21/20**: invalid input must be rejected, and the saved score must remain 19. Blank is unrecorded; zero is a recorded score. Principal cannot encode Teacher scores.

## 3. Enter a requirement status yourself

1. As the assigned Teacher, open Requirements > **DEMO - Mathematics Activity**.
2. Update Clara from **Pending to Submitted**. Note: `DEMO test: received Clara's mathematics activity.` Save.
3. Return as Principal, reload the dashboard/report for the same year. Demo requirement statuses now contribute **Submitted 2, Missing 1, Pending 0**.
4. Open the requirement and its history. The same permanent Student ID is used, and the correction must remain after refreshing.

To create your own separate requirement, use Title **DEMO - Mathematics Practice 2**, Subject **Mathematics**, Section **DEMO - Principal Walkthrough**, Description **Practice requirement for manual testing**, and an appropriate due date. New roster records start Pending. Each student/requirement pair is counted separately; these counts are requirement records, not unique students.

## 4. Enter your own attendance through the existing Teacher scanner

1. Teacher > Attendance > Student QR cards. Select the DEMO section; generate Clara's QR card and download the QR image.
2. Select today's date in Attendance and choose Time-in. Scan the generated QR or upload its image.
3. Principal > Attendance: use the same date and DEMO section. Verify the saved record, then reload Dashboard using that date. Time-in count should increase by one if this is Clara's first record for that day.
4. Attendance created on another date is not shown in today's dashboard counts. Do not expect the November 13 seeded records to appear as today's scans on a later day.

## 5. Permissions and unfinished modules

- Principal: school-wide monitoring, academic review, administrator access and authorized fallback setup. Grade scores and attendance scanning remain Teacher-only.
- ICT: technical setup/account/security reports; no new grade, attendance, Early Warning or intervention access.
- Teacher/Guidance: no Principal dashboard/report/account-management access. Their existing authorized module functions remain unchanged.
- Principal Early Warning and Interventions show explicit Pending pages with working links to saved academic/attendance records. They do not offer pretend save buttons or fictional cases. These modules will be implemented in their planned stages.

## Repeating the walkthrough loader

An explicit helper is available: `.venv\Scripts\python.exe manage.py seed_principal_demo --teacher-id 5`.

It reuses labeled demo rows, preserves existing edits, does not change passwords or policy, and does not automatically run on page loads or migrations. Running on a later day can add that day's two demo attendance entries. A finalized demo book must be explicitly reopened before the loader can add walkthrough data. An LRN collision with an existing non-demo learner aborts the transaction.

## Verification and next stage

- 387 automated regression tests passed using isolated SQLite.
- 28 browser layout checks passed across desktop/tablet/mobile widths, including date/year filtering, matching CSV values, print/PDF, pending states and ICT separation.
- Original records in 29 business models were fingerprinted before and after inserting DEMO data; existing values and credentials were unchanged.
- No database migration was needed for Part 1.

**Ready for your manual acceptance test.** Once these checks behave correctly for you, Part 2 is School Setup and Student Directory: assignments, eligible roster access, validation, student history and profile connections. The complete Principal role remains in progress until its dependent modules and final acceptance testing are finished.
