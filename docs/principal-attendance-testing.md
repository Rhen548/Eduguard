# Principal / Super Admin attendance monitoring

This change connects the Principal's attendance page to saved Teacher attendance. It is read-only: Principal scanning, QR issuance, manual correction, automatic Late/Absent classification and SMS sending are not added. Teacher scan/update behavior is unchanged. No database migration is required.

## Sample checks

Login as Principal/Super Admin, Ctrl+F5, then open **QR Attendance**.

| Field | Sample input |
| --- | --- |
| School year | Your existing active school year, e.g. 2026-2027 |
| From date | Today for live testing; an actual scan date for history |
| To date | Same as From date for a daily report |
| Grade | Existing grade, e.g. Grade 10 |
| Section | Matching existing section, e.g. Aguinaldo |
| Student name or LRN | Exact LRN of an existing student in that section, or their name |

Use the actual sections and students in your database. These examples do not create any records.

Expected: the table displays the saved time-in/time-out, recorded class/year, recording Teacher, and recording status. Sample counts, Demo QR scan, sample CSV and simulated SMS cards are absent from the Principal page.

## Meaning of the summary

- **Current active roster:** active students with section assignments matching school year, grade, section and student search.
- **Time-in records:** saved attendance entries within the selected date(s).
- **Time-out records:** those entries with a saved time-out.
- **Not recorded:** shown for a single-day report; current active roster members without a matching record for that selection. It never means Absent. This current-roster reference also applies to past dates because historical enrollment snapshots are not available.
- **Unique students recorded:** replaces Not recorded in a date-range report. A student with two daily records counts as two records and one unique student. Range tables/CSV include recorded entries only; no missing school days are invented.

Historical rows follow the section/year saved on the attendance record, even after the student transfers or becomes inactive. Student names/LRNs reflect the linked student record; this is not a historical name/enrollment snapshot.

## End-to-end Teacher-to-Principal check

1. Use separate browser profiles or browsers: Teacher in one, Principal in another, so their login sessions do not replace each other.
2. Principal: select today's date and a class/student that the Teacher can scan.
3. Teacher: scan an existing generated student QR in Time-in mode.
4. Expected: Principal table and summary update within about 10 seconds without a manual page refresh.
5. Teacher: choose Time-out and scan again. Expected: Principal shows the saved time-out and Completed status.
6. Teacher: a new Time-in updates to the latest scan time and reopens the daily record under the already-agreed Teacher policy. Expected: Principal reflects that saved record; this page does not change the scan policy.

The Philippine clock is synchronized to server time. Hidden tabs pause polling and refresh on return. If session access expires, automatic updates stop and the records area is hidden until login/reload.

## CSV

Apply the intended filters, then select **Export attendance CSV**. Expected: the same filtered selection, with actual dates, saved times including the +08:00 offset, saved class/year, recording Teachers and status. A single-day report includes Not recorded rows from the current active roster; a range includes saved records only. Spreadsheet formula prefixes in exported text are neutralized.

## Scan history

Select **View history** on a recorded row. Expected: only audit entries for that attendance record, with actor, action timestamp and the saved message. Newer scan-update messages include previous times. Older actions that did not log previous timestamps cannot be reconstructed; an empty history is shown honestly. The page does not provide manual correction or delete actions.

## Validation and permissions

| Check | Expected |
| --- | --- |
| From date after To date | Form error; no records/export |
| Future date | Form error |
| Range longer than 366 calendar days | Form error |
| Section outside selected year or grade | Form error |
| Unknown/malformed section or school year | Form error |
| Name search with multiple words | Each word must match the student's name/LRN |
| Pagination or live refresh | Same filters retained |
| Teacher/Guidance/ICT opening Principal export/live/history URLs | HTTP 403 |
| Anonymous access | Login redirect |
| POST to Principal attendance/export/live/history | HTTP 405 for an authorized Principal; no write |

Guidance retains its existing preview. Teacher QR-card, scan, export and live endpoints retain their existing permissions. Other Admin/Teacher modules, login/OTP and Emerging Technology are outside this change.
