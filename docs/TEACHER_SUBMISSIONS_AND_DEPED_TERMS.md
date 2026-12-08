# Teacher submission tracking and DepEd terms

Implemented 15 November 2026. This is assessment submission tracking in Grade Management, separate from Lesson Plans and Requirements. No ML training or application prediction integration was performed.

## Configured calendar

SY 2026-2027 uses three terms:

| Period | Start | End |
| --- | --- | --- |
| Term 1 | 2026-06-08 | 2026-09-15 |
| Term 2 | 2026-09-16 | 2026-12-18 |
| Term 3 | 2027-01-04 | 2027-04-08 |

Sources: [PIA report quoting DepEd and the exact term dates](https://pia.gov.ph/news/deped-ensures-readiness-for-implementation-of-three-term-school-calendar/) and [DepEd-managed calendar reference](https://sites.google.com/deped.gov.ph/weaccess/three-term-school-calendar). School-specific dates from Julio R. Hernandez Integrated School were not publicly verified; the national calendar is used per the user's instruction. The term end is 8 April; PIA's closing sentence mentions 9 April for the school-year end, while the DepEd-managed reference lists 9 April as the start of the end-of-school-year break. The configured teaching-period envelope ends on the verified Term 3 end, 8 April.

Existing four-quarter periods, gradebooks, rosters, assessments, scores, and results were retained with their original IDs. They are labeled legacy quarter when the school year now uses terms. Their previously unknown quarter dates remain blank. Existing grades were not moved or copied to terms. New gradebooks use the school's selected calendar type. Reports and previous-period comparisons keep term and quarter records separate.

Calendar setup did not change the confirmed project grading weights for Grades 4-10: Written Works 20%, Performance Tasks 50%, Examination 30%. These are the user's configured school/project weights, not a claim that the calendar order establishes those weights. Transmutation stays pending until the applicable policy is confirmed.

## Quick test with existing saved demonstration record

1. Sign in as the assigned Teacher, username **juan01**. The separate **teacher01** account currently has no subject teaching assignment for this demo class.
2. Click **Grade Management** in the sidebar.
3. Click the saved **DEMO-MATH ? Mathematics** record for **Grade 7 - DEMO - Principal Walkthrough**, **1st Quarter**. It is retained as a legacy record.
4. In **Grade Recording**, below the desired assessment's score, click **Unknown / not reviewed** to open its submission controls.
5. In **Submission status**, choose **Submitted**. Enter **2026-11-13** in **Actual submission date** for the existing DEMO assessment dated 13 November. Leave the score unchanged to test submission-only updates.
6. In **Recording / correction note**, enter **Checked the actual paper submission date.** Click **Save Record**.
7. Refresh the page. The selected status/date must remain; the score and Initial Grade must remain unchanged. Click **Grade Computation** and **Grade Reports**, then return to **Grade Recording** to check persistence.
8. To test a different state, choose **Confirmed not submitted** and enter **2026-11-15** in **Not submitted as of**, then **Save Record**. Use this only for a demonstration student whose non-submission you are deliberately testing. The actual-submission date is cleared. No zero score is inserted.
9. To clear a demonstration review, choose **Unknown / not reviewed** and **Save Record**. Both dates are cleared, with the correction retained in the activity log. Raw scores are independent of this choice.

Alternative: click **Scores & submissions** under an assessment header. Change the status/date for a displayed student, fill **Recording / correction note**, and click **Save this page of scores**. Both entry methods use the same saved GradeScore records. Only the displayed page of the individual assessment form is saved.

Expected validation: Submitted requires an actual date; Confirmed not submitted requires an as-of date; dates cannot precede the assessment date or be in the future. A genuinely late submission after the due date is allowed. Unknown is not treated as missing work. A blank score stays incomplete; zero stays a recorded zero. Invalid entries or a stale concurrent edit retain unsaved browser edits and block tab navigation until corrected/reloaded.

## Check the new terms as Principal

1. Sign in to the Principal account.
2. Click **Advanced Administration**, then **Grading Periods**.
3. Confirm Term 1-3 and the dates above. The original four quarters remain visible as legacy history, so seven total periods for SY 2026-2027 is expected.
4. Click **Grade Management** and open the same Teacher record. Submission statuses are readable; Principal cannot encode Teacher scores/submissions.

## Create your own Term 2 record

1. Sign in as **juan01**, then click **Grade Management**.
2. Select **School year: 2026-2027**, **Grade level: Grade 7**, **Section: Grade 7 - DEMO - Principal Walkthrough**, **Subject: DEMO-MATH ? Mathematics**, **Grading period: Term 2**.
3. Click **Load Record**. If no record exists, click **Create & Save Record**. The new term starts empty; previous quarter scores are not copied.
4. Click **+ Written Work**. Sample: Title **Term 2 Quiz 1**, maximum **20**, assessment date **2026-11-13**, due date **2026-11-13**; click **Save**.
5. Add **+ Performance Task** with maximum **50**, and **+ Examination** with maximum **50**, using dates within Term 2. Use past or current assessment dates when recording actual scores.
6. For one demonstration student enter **18**, **45**, **40**, respectively, and optionally record the real submission status/date separately. Click **Save Record** after entering a correction note.
7. Expected Initial Grade: **87.00** (18/20 x 20 + 45/50 x 50 + 40/50 x 30). Other students without all scores remain incomplete. Transmuted Term Grade remains pending while policy is unconfirmed.
8. Click **Grade Computation** to verify the same saved scores. Click **Grade Reports** to see exactly three term columns. Test **Print Term Report / Save as PDF** and **Export Term Report CSV**.

## Implementation and verification

- Additive migrations: academic.0015_submission_tracking and academic.0016_period_calendar. Existing explicit submitted_on values are retained as Submitted; scores and encoding timestamps never fabricate submission dates or review timestamps.
- Calendar command: configure_deped_calendar previews without changes; --apply configures the verified dates, logs changes, preserves legacy records, and can be repeated without duplicate periods. Conflicting existing dates cause a rollback/refusal.
- Teacher ownership, active teaching assignments, finalized-record restrictions, optimistic version checks, atomic saves, and Principal read-only permissions are preserved.
- Dedicated submission_recorded_at/by distinguish a submission review from raw-score encoding time. Historical changes are logged; the full future ML as-of snapshot adapter is still separate work.
- Existing MySQL tables use mixed collations. Calendar filters compare each calendar column with explicit values rather than comparing different-collation columns, avoiding MySQL error 1267 without altering unrelated tables.
- Automated verification uses an isolated SQLite test database. Actual MySQL migrations, calendar configuration, and authenticated read-only page rendering were also checked. Browser snapshots were tested with simulated failed saves; no test submission was written to live records.

Final verification: **434 automated tests passed** across apps.academic and apps.accounts. Django system checks and migration consistency checks passed. Browser checks passed for Teacher unified entry, individual assessment entry, and Principal read-only display, including required dates, status changes, autosave payloads, and retention of edits after a simulated version conflict. Original-data fingerprints matched after excluding only the approved calendar changes and their four audit entries. Frozen model SHA-256 was unchanged.
