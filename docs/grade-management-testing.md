# Grade Management: current interface and acceptance testing

The Teacher enters raw assessment scores; EduGuard computes Percentage Scores, Weighted Scores and the Initial Grade using the record's retained policy.

Current Grades 4-10 project weights are **Written Works 20%, Performance Tasks 50%, Examination 30%**. This is the owner-confirmed project configuration. Historical class records keep their saved policy; inspect **Class details** before comparing results. Grades 1-3 keep their configured subject groups. Kindergarten uses descriptive observations.

Final transmutation remains unconfirmed. An Initial Grade is provisional, not a published report-card grade. Missing results remain incomplete rather than zero or failed. The design update does not configure or change any grading policy.

## Setup prerequisites

Use the existing school records or a separate test record created through the authorized screens:

- An active school year and an active subject.
- A class section and eligible students in the Student Directory.
- An active subject teaching assignment for the Teacher, subject and section. Advisership alone does not authorize grading.
- A grading period in the same school year. Assessment/due dates must fit the configured period or school-year bounds.

Teacher: **Grade Management > Load Record** after selecting the five filters, or open an existing saved class record. **Create & Save Record** and **Create class record** retain their existing checks. The roster uses permanent Student IDs in GradeEnrollment; moving a student's current section does not move or delete their historical grades.

## Approved workspace redesign - 16 November 2026

The approved design is implemented for Teacher entry and Principal read-only review. The existing three views are now labeled **Score Entry** (Grade Recording), **Computation** (Grade Computation), and **Reports** (Grade Reports). **Assessments** collects the existing assessment edit, score/submission entry and removal actions.

The server computation in `grade_services.py` and the exact Initial Grade preview function are unchanged. The redesign adds presentation, student selection and scoped search only; it does not change stored policies, scores, rounding, transmutation or grade finalization rules.

### Open the new layout

1. Sign in as the assigned **Teacher**.
2. Click **Grade Management**, then press **Ctrl + F5**.
3. Open an existing class record, or select **School year**, **Grade level**, **Section**, **Subject**, and **Grading period**, then click **Load Record**.
4. **Score Entry** shows the class score sheet on the left and the selected student's **Grade breakdown** on the right. Click a student's name or focus one of their score fields to select that student.
5. Click **Written Works**, **Performance Tasks**, or **Examination**. The actual configured weight is displayed on each control. The other score inputs remain in the form, so changing component does not discard edits.
6. Enter a name or LRN in **Find student...** and press **Search**. This searches the complete authorized class roster, including later pages. **Next** and **Previous** retain the search, class scope and component.

### Sample scores for a separate test record

For a Grades 4-10 test record with the current 20/50/30 policy, create these assessment entries through **+ Assessment**. Select the appropriate component before adding, or choose it in the assessment form. Use assessment/due dates within the selected grading period.

| Component | Assessment title | Highest possible score | Student score |
| --- | --- | --- | --- |
| Written Works | Quiz 1 | 20 | 18 |
| Performance Tasks | Task 1 | 50 | 45 |
| Examination | Exam 1 | 50 | 40 |

Expected Initial Grade: **87.00**: Written Works **18.00**, Performance Tasks **45.00**, Examination **24.00**. These are sample inputs for a test record; do not compare this result with an older record retaining a different policy.

1. Enter the score in the appropriate component, switch to the next component and enter its score.
2. The selected student's **Grade breakdown** updates as a preview. A blank or invalid score remains incomplete, not zero or a failing grade.
3. Where applicable, open the submission summary to record **Submission status** and its actual date or **Not submitted as of** date. Numeric scores do not imply a confirmed submission date.
4. Under **Reason for change**, enter `UI test: encoded checked assessment scores.`
5. Click **Save changes**. The page reloads with **Scores saved** and preserves the selected component/student.
6. Refresh. The saved scores and **87.00** Initial Grade should remain.
7. Click **Computation** and **Reports**. They use the same backend records. Switching views saves pending valid score/submission changes first; invalid entries are revealed and prevent the save/navigation.
8. **Term Grade** or **Quarterly Grade** remains unavailable while the transmutation policy is unconfirmed. The finalization control follows the existing backend readiness rules.

### Assessment editing and reports

- Click **Assessments**, then **Edit**, **Scores & submissions**, or **Remove** on an assessment. These are the existing version-checked routes. Removal retains archived scores and still requires the existing confirmation.
- Changing a highest possible score uses the original recomputation service. For the sample above, changing Quiz 1 from **20** points to **40** points changes the Initial Grade to **78.00** while the raw score remains **18**.
- Open **Policy, archived entries and history** to review the retained policy, corrections and archived entries. Existing restore and policy actions remain available to their authorized roles.
- **Print** and **Export CSV** at the top use the full saved class record, as before. Save changes first. Search and roster pagination narrow the on-screen view; they do not change the scope of those existing full-class exports.
- The **Reports** view retains its existing term/quarter history print/PDF and CSV controls.
- As **Principal**, open the same record and select students/components to inspect their grades. There are no writable score fields, **Save changes**, or Teacher assessment-edit controls. **Grading policies** and **Subject category mapping** remain in the policy/history section.
- Kindergarten uses **Observations**, with descriptive rating/observation fields and no numeric grade computation.

### Completed validation

- **533 automated tests passed** in isolated SQLite, including existing grading, submission tracking, academic history and role restrictions.
- Real browser-to-Django tests passed **16 workflows** using a disposable SQLite database: component retention, exact previews, invalid hidden score handling, saving, reloading, navigation with pending edits, computation/reports, accurate CSV/print, maximum-score changes, subject separation, Principal read-only selection, empty search, and Kindergarten editing/persistence.
- Layout checks passed at **1600, 1366, 900 and 390 px**, without page overflow, JavaScript errors or missing resources.
- The computation source, exact Initial Grade preview function and write/export handlers were verified unchanged. School data and all 12 trained artifacts were preserved. No migrations were run and no real student test records were inserted.
- UI previews: `docs/ui-previews/grade-workspace-v2/`. Protected backup and verification: `private_media/.maintenance/grade-workspace-redesign/`.

The next pending task remains **free SMS gateway connection and an actual phone-receipt test**.

## Other retained safeguards

- Negative, nonnumeric, excessive-precision and above-maximum scores are rejected. Invalid saves retain the edits on the page and do not partially update other cells.
- Zero is a recorded score; blank is unrecorded. Deleting an entered score requires an explicit correction save and is audited.
- Changes use the existing gradebook version. A stale save is rejected rather than overwriting a newer Teacher update.
- Removing a student or assessment archives it. The retained score/submission history can be restored without duplicate students.
- Policy changes create/apply versions; historical policies are not silently edited.
- Finalization requires every active roster member's complete results and, for numeric grading, a confirmed transmutation policy. The assigned Teacher can reopen a finalized record through the existing confirmation/reason flow.
- Student history for Early Warning reuses the same saved grade relationships. The UI redesign does not run model inference or insert AI risk labels.
- CSV preserves the literal LRN. In Excel, import that column as Text when leading zeroes matter.
