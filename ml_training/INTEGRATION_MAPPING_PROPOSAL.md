# EduGuard Early Warning: mapping review and integration proposal

> Historical proposal. The later authorized preparation has now been implemented; see [the current preparation and eligibility record](../docs/EARLY_WARNING_PREPARATION.md). The proposal below records its original review stage. Live school prediction activation remains a separate step.

**Status: review/proposal only. No application changes, migrations, database reads/writes, or web integration performed.** Source code and the frozen model contract were inspected. No research dataset was imported into school records. Actual database completeness was not measured in this review.

The fixed research dataset is OULAD. This proposal does not require a school-provided training dataset. The existing EduGuard records would supply prediction inputs when the feature adapter is later authorized and implemented.

## 1. Existing structure and findings

Reviewed sources:

- `apps/academic/models.py`: Student, GradeEnrollment, Gradebook, GradingPeriod, GradeAssessment and GradeScore.
- `grade_forms.py`: AssessmentForm and ScoresForm.
- `grade_workspace.py:save_record`: unified recording saves raw scores/observations and recorded_at, not submitted_on.
- `grade_views.py:score_entry`: assessment score-entry form can save optional submission dates.
- `grade_services.py`: teacher-owned gradebooks and assigned-teacher encoding permissions.
- `views.py:PAGE_ROLES` and `early_warning`: page access and current pending/sample screens.
- `ml_training/final_model/contract.json`: exact feature order, day-56 cutoff and reference ranges.

Identity chain: **Student → GradeEnrollment → Gradebook → Subject + ClassSection + GradingPeriod + SchoolYear**. Use database IDs throughout; do not join students by display name or treat OULAD IDs as EduGuard IDs.

Key findings:

1. Assessment and due dates exist; the form checks due >= assessment and available period/year bounds.
2. GradingPeriod.start_date/end_date exist but are optional. An unspecified start cannot be inferred from the first score, first assessment or current date.
3. GradeScore.submitted_on is optional. A recorded raw score with no submitted_on does not establish when it was submitted. A blank score/date does not establish non-submission.
4. The unified Grade Recording save path does not collect/update submitted_on. Separate assessment score entry supports it. The two workflows therefore cannot yet guarantee complete model inputs.
5. GradeScore.recorded_at records the latest encoding/correction, not necessarily first submission or first knowledge time. Scores/dates can be edited and assessments/roster entries can be archived; current rows alone are not immutable day-56 snapshots.
6. The Principal Early Warning page is currently a pending screen. Teacher/Guidance Early Warning uses `WARNINGS` sample data. None of those displays is a live model prediction.

## 2. Proposed feature mapping

One prediction unit: **one permanent Student ID / gradebook / subject / section / school year / grading period / fixed cutoff**. Do not combine subjects, quarters or transferred sections.

Research mapping: WW/PT assessments correspond conceptually to non-exam TMA/CMA opportunities. QA/exams and Kindergarten observations are excluded. This is a documented prototype mapping, not a claim of curricular equivalence or school validation. School exemptions/credit transfers must not silently be treated as ordinary missing work; OULAD banked-credit rules have no automatic school equivalent.

Let D be the set of supported assessments known/assigned to this student at the cutoff and due by that cutoff; N = |D|. Let S be the subset **confirmed submitted on/before the cutoff**, and M = |S|. A confirmed late submission can still be in S. Assessments submitted after the cutoff cannot contribute to early completion or timing. Unknown submission states must block scoring rather than being treated as confirmed missing work.

| Exact model input | Proposed computation from existing records | Availability / gap |
| --- | --- | --- |
| early_assessments_due | N; distinct supported GradeAssessment IDs assigned to the student's gradebook/roster at cutoff | due_date exists; historical assignment/creation and exemption state need explicit handling |
| early_submissions_completed | M; distinct D IDs with confirmed GradeScore.submitted_on <= cutoff | date exists but is optional; missing-state confirmation is absent |
| early_completion_rate | M / N, only when N > 0 | never use raw_score presence as a substitute for submission date |
| days_since_last_submission | (cutoff calendar date - latest qualifying submitted_on).days | null if M=0; no invented zero for unknown timing |
| early_on_time_completion_rate | count(S where submitted_on <= assessment.due_date) / N | dates plus confirmed states are required |
| early_mean_submission_delay | mean((submitted_on - due_date).days) across S | negative means early; null if M=0 |
| early_submission_day_span | (latest submitted_on - earliest submitted_on).days across S, only if M >= 2 | null for M<2; same-day submissions legitimately give zero |

No raw score, final grade, QR attendance, demographic field, student ID or teacher feedback enters this submission-only model. Zero raw score is a real score and does not determine whether an assignment was submitted. Learning-material and lesson-plan submissions concern different entities and must not be substituted for learner assessments.

## 3. Observation date and day 56

Recommended prototype anchor: **GradingPeriod.start_date** for that gradebook. Require a configured end date as a scope check. The quarter must contain the trained observation point; do not rescale a shorter quarter or silently use day 28/another day.

- Treat the anchor as **day 0**, matching OULAD's relative-day convention.
- Cutoff date = anchor + 56 **calendar** days, inclusive. This is not 56 school days; weekends/holidays do not shift it.
- Before the cutoff has elapsed, show **Observation period not complete**; do not score with the day-56 model prematurely.
- Submission/due date comparisons use Philippine calendar dates. For recorded_at knowledge checks, use an explicit Asia/Manila end-of-cutoff-day boundary converted to UTC; never rely on host local timezone.
- Later data must not advance the cutoff or alter an already frozen prediction. An authorized corrected snapshot would be a new version, retaining the previous input/output provenance.

**Example only, not an actual school schedule:** anchor 2026-08-03 → cutoff 2026-09-28. An assignment due 2026-09-29 is excluded. A submission on 2026-09-29 for an earlier due assessment is excluded from cutoff-completed work; it is not erased from school records.

For a past cutoff, current corrected rows are insufficient evidence that all data were known at that time. Do not automatically backfill historical model predictions from present-day records. Until the necessary history/snapshot rules exist, report **Historical data not verified**. In particular, recorded_at > cutoff can mean late encoding or a correction; it cannot be used as the original submission time.

## 4. Missing-data and support rules

Proposed application statuses (not implemented):

| Situation | Display / behavior |
| --- | --- |
| Missing period dates | Not enough data — configure observation dates |
| Cutoff after period end | Unsupported observation window |
| Current date before completed cutoff | Observation period not complete |
| No assessments due | No assessments due — no prediction, no risk label |
| Any relevant assessment has unknown submission state/date | Not enough data — review submission tracking |
| Confirmed no submissions despite due opportunities | Valid input: M=0, rates=0, timing=null; this is not zero grading |
| Partial confirmed submissions and confirmed missing work | Compute the seven features; preserve missing timing where appropriate |
| Inconsistent/future dates, duplicate entries, wrong cohort or unsupported category | Data needs review — reject scoring |
| Historical availability/assignment cannot be reconstructed | Historical data not verified |
| Values outside frozen model's reference ranges | Outside training reference — suppress ordinary risk classification by default; show a review notice |
| Model missing, altered checksum or schema mismatch | Prediction unavailable — preserve all school records |

The scorer currently flags out-of-reference inputs but can still return a research score. The recommended future application guard is stricter: do not display that score as an ordinary supported prediction. For example, the frozen reference due-count range is **1–4**; a school record with 20 quizzes must not be divided, capped or relabeled to make it fit. Further dataset/model work or an explicitly reviewed scope would be required for such a record.

### Required submission-tracking decision

Recommendation for a later authorized change: distinguish **Submitted (with actual date)**, **Confirmed not submitted as of the cutoff**, and **Unknown/not reviewed**, without changing the meaning of a blank/zero grade. A score-only save must not automatically fabricate submission dates or a missing-work confirmation.

Both unified recording and separate assessment entry need consistent handling. A practical future implementation also needs immutable prediction snapshots containing cutoff, roster/assessment IDs, source versions, seven inputs, model hash/threshold and generated time. Snapshot corrections must be versioned and authorized. No migrations, new tables or form changes are made in this review; reuse existing structures where sufficient and propose schema changes separately before coding.

## 5. Proposed user flow and permissions

**Flow:** Early Warning → school year / grade / section / subject / period → selected roster → data readiness checks → supported input preview → OULAD research prediction → details and source-data explanation.

Each row should show student identity, subject/period, cutoff, readiness status and research output. Details should show the seven feature values, their source dates, model version and threshold. No percentage should be labeled as a calibrated probability of school failure. Avoid arbitrary Low/Medium/High bands, official Pass/Fail grades, automatic intervention cases or guardian alerts.

Suggested output wording: **OULAD research signal: flagged / not flagged**, with the original target definition **Fail/Withdrawn versus Pass/Distinction** in details. A not-flagged result is not assurance of future school success. The default visible notice should identify the model as an OULAD-trained prototype.

### Code-derived current page access and proposed data scope

| Role | Current Early Warning page access | Proposed connected scope |
| --- | --- | --- |
| Principal/admin (including Django superuser mapping) | Allowed; currently pending screen | All permitted academic cohorts, readiness and research results; do not grant score editing |
| Teacher | Allowed; currently sample indicators | Subject gradebooks the teacher is assigned/authorized to access; advisership alone does not grant other teachers' subject gradebook access |
| Guidance | Allowed; currently sample indicators | Only an explicitly confirmed guidance monitoring scope; do not infer permission to browse raw grades/attendance from page access |
| ICT Coordinator | Denied by existing PAGE_ROLES for Early Warning | Keep denied; technical account role does not imply academic-record access |

The existing code allows Guidance at attendance-page level, while earlier conversation described a narrower intended policy. This is a code/policy discrepancy to reconcile with the paper before any permissions work; this proposal grants no new attendance access. No paper contents were re-read in this review, so this matrix describes current code/proposed scope rather than asserting paper compliance.

When connected, all requests, details and exports must enforce data scoping on the server, not merely hide UI links. Replace sample Teacher/Guidance indicators in the authorized future Early Warning implementation; never associate sample warnings with real students by name. Preserve all unrelated modules and their permissions.

## Proposed implementation order, subject to separate authorization

1. Review/approve this mapping, category scope, observation anchor and Guidance access scope.
2. Complete submission-state/date handling consistently in the existing grade workflow; define historical availability/snapshot rules.
3. Implement and test a read-only aggregate builder using the frozen seven-input contract and readiness statuses.
4. Connect the final trusted artifact behind server-side role/cohort checks, with research-only presentation and explicit unsupported states.
5. Test IDs/cohort isolation, dates/cutoff boundaries, no-due/unknown states, frozen snapshots, model failures, stale edits, exports and unchanged grading behavior.

No additional random training is proposed to solve missing application records. The frozen model package is available; the identified application mapping and provenance gaps must be handled explicitly before connected outputs are shown.
