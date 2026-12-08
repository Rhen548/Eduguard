# Early Warning integration preparation

> Historical preparation record. The later authorized integration is now implemented and active. See [the current presentation and SMS testing guide](EMERGING_TECH_PRESENTATION.md). References below to disabled integration and zero demo predictions describe the earlier preparation stage.

Prepared on 15 November 2026. Technical preparation is available for a **controlled OULAD research integration**. Live school predictions are still disabled. Training was not repeated and the frozen model, threshold, training data and saved training results were not replaced.

## What is complete

- A read-only preparation page joins permanent Student IDs through GradeEnrollment, Gradebook, Subject, ClassSection, GradingPeriod and SchoolYear. Student names are display labels, not join keys.
- Grade Recording and separate assessment score entry capture source evidence when saved. Student section/status changes and grading-period edits also record affected class states. Existing score calculations and permissions are retained.
- Submission-only feature mapping has been compared with the original training feature builders. Exams, raw grades, attendance, student identities and demographics are not predictors.
- A prospective source journal records what the application actually knew, with a server timestamp. It cannot turn a current entry into past knowledge.
- Verified inputs can be frozen after the observation window. Source evidence, frozen inputs and future prediction results have integrity seals, protected relationships, uniqueness constraints and application-level append-only behavior.
- The trusted frozen model runs in the existing separate ML environment. Django sends only seven features and cutoff day through standard input. The worker does not receive student IDs, database credentials or email secrets. Worker errors leave academic records intact.
- Principal can inspect academic preparation records. Teachers can inspect only their active subject/class assignments. Guidance and ICT have no access to these preparation details; their existing module permissions are unchanged.
- Missing data, unsupported observation windows, unverified history, invalid inputs and values outside the model reference stop scoring. No student receives a fabricated result.
- The new ML directory access rule blocks direct Apache/WAMP downloads of training files and model artifacts. Python filesystem access still works.

## Current actual data: not yet prediction eligible

The existing class record **DEMO-MATH / Mathematics / legacy 1st Quarter**, gradebook ID **1**, has three learners and no confirmed period start/end dates. It correctly shows **Period dates required**, with **0 student inputs ready**. Its existing scores and grades were preserved.

One baseline source state was captured at the actual preparation time. There are **0 frozen student inputs and 0 saved predictions**. That baseline cannot prove what was known before it existed.

The currently configured Term 2 starts 16 September 2026. Under the frozen day-56 convention its cutoff is 11 November 2026, already past the first source capture. Creating a Term 2 record now would therefore show **Historical evidence unavailable**. Entering old submission dates now does not repair that historical knowledge gap.

Do not assign invented dates to the legacy quarter, alter the computer clock, backdate source rows, replace unknown submissions with missing work, or delete quizzes to force eligibility. A future observation window can accumulate real source evidence prospectively. The currently configured Term 3 example starts **4 January 2027**, has cutoff **1 March 2027**, and completes at **2 March 2027, 12:00 AM PHT**. These dates are derived from the existing period configuration; this document does not assert a newly verified school calendar.

Technical preparation permits the next integration step with these eligibility gates. It does **not** make the existing legacy record eligible or establish Philippine K-12 predictive validity.

## Test it through the interface

### Principal account

1. Sign in with the existing **Principal / Super Admin** account.
2. Click **Early Warning** in the sidebar.
3. Click **Check model input readiness**.
4. In **Subject / class record**, select the saved **DEMO-MATH — Mathematics** record.
5. Click **Check input readiness**.
6. Expect **Student inputs ready: 0** and **Period dates required** for the three learners. This is a working validation result, not a broken model.
7. Click **Export readiness JSON**. The download should contain gradebook ID 1, `MISSING_PERIOD_DATES`, null features, and `live_integration_enabled: false`.
8. Reload the page. The selected record remains in the URL, and the stored academic records remain unchanged.

You can also open `/early-warning/preparation/?book=1` while signed in. A Teacher account with no matching active subject assignment must not receive this record's details or export.

### Teacher input workflow

Use **juan01**, the existing assigned Teacher for the demo mathematics record. **teacher01** does not own that subject assignment.

1. Click **Grade Management**, choose the correct school year, class, subject and grading period, then click **Load Record**.
2. In **Grade Recording**, open **Scores & submissions** under an assessment, or open a student's submission status in the unified record.
3. Select **Submitted** only for work actually submitted and enter its actual submission date. Select **Confirmed not submitted** only after checking, with its actual as-of date. Use **Unknown / not reviewed** when the evidence is unavailable.
4. Save through the existing form. In the unified record, fill in **Recording / correction note**, then click **Save Record**.
5. Go to **Early Warning → Check model input readiness**, select the same class record, then click **Check input readiness**.

Recording submission evidence now starts truthful present-day history. It does not make a past cutoff verifiable. A raw score, including zero, never substitutes for submission evidence.

Example form values **only if they describe a real reviewed submission**: score `18` out of `20`, status **Submitted**, actual date `2026-11-15`, note `Recorded checked written work and actual submission date.` The assessment date must be on/before that date. Do not apply this example to real learners without checking their work. No sample records were inserted into the live database by this preparation task.

### When a future record becomes eligible

The period needs confirmed dates containing day 56; source evidence must exist by that cutoff; all relevant WW/PT opportunities need cutoff-complete submission evidence; the permanent student must belong to the cutoff roster; and all inputs must pass the frozen reference checks. Confirmed non-submission needs a review as of the cutoff day, captured by the end of that Philippine day. Earlier missing-work reviews do not establish continued non-submission at cutoff.

After these checks pass, the page shows **Inputs ready**, expandable **Seven model inputs**, and **Freeze verified inputs**. Review the checkbox about ordinary WW/PT work and exemptions before freezing. Repeating the freeze reuses the same verified snapshot; it does not overwrite history. Freezing prepares inputs and does not execute the model.

## Terminal checks: no retraining required

Run from `C:\wamp64\www\Eduguard` in PowerShell.

Check the trusted package and separate ML runtime using the public example, with no school record scored:

```powershell
.\.venv\Scripts\python.exe -B manage.py prepare_early_warning --check-model
```

Expected: `Frozen package/runtime check passed ... No school record was scored or saved.` For machine-readable output, add `--json`.

Audit existing records without modifying them:

```powershell
.\.venv\Scripts\python.exe -B manage.py prepare_early_warning --user principal --json
```

Run the regression suite in a separate, in-memory database:

```powershell
.\.venv\Scripts\python.exe -B manage.py test apps.academic apps.accounts --settings=config.test_settings
```

To inspect the frozen model's public example output directly in the isolated training environment:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\research_predict.py ml_training\final_model\example_input.json --final
```

This is inference, not another training run or an accuracy measurement. Existing training accuracy and evaluation limitations remain in `ml_training/final_model/REPORT.md`.

For maintenance only, `prepare_early_warning --user principal --capture-baseline` captures the current class states. Repeating it with unchanged inputs is idempotent. It never reconstructs an earlier observation date. Normal read-only page visits and exports do not create source history.

## Frozen mapping and meaning

Mapping version: `oulad-submission-period-v1`. Model: `OULAD final research candidate / 20261113_211916_705867_e49d42`. Threshold: `0.4600246696484833`.

Anchor = confirmed period start, treated as day 0. Cutoff = anchor + **56 calendar days**, including the complete cutoff day in Asia/Manila. Scoring inputs are available from midnight of the following Philippine day. This is not 56 school days.

Use the latest integrity-verified source recorded by the cutoff. Define N as the number of ordinary WW/PT assessments due by the cutoff and M as their confirmed submissions by that cutoff. QA/exams and Kindergarten developmental assessments are excluded.

| Exact input | Definition |
| --- | --- |
| `early_assessments_due` | N distinct supported due assessment IDs |
| `early_submissions_completed` | M distinct confirmed completed assessment IDs |
| `early_completion_rate` | M / N |
| `days_since_last_submission` | Calendar days from latest confirmed submission to cutoff; null if M = 0 |
| `early_on_time_completion_rate` | Confirmed submissions on/before their due date, divided by N |
| `early_mean_submission_delay` | Mean submission date minus due date; negative means early; null if M = 0 |
| `early_submission_day_span` | Latest minus earliest confirmed submission date; null if M < 2; same-day submissions legitimately give zero |

No due assessments means no model call. Unknown work blocks that student's input rather than becoming zero completion. Exempt or credited work has no automatic school equivalent to OULAD banked work; it requires review and must not be marked missing to obtain a prediction.

The frozen reference includes **1–4 due assessments**. More quizzes can be academically legitimate but are outside this model's reviewed input support. They are not capped, deleted, split into artificial periods or silently rescaled. Different input distributions may require a separately reviewed model/mapping change.

The output predicts an OULAD research outcome grouping (Fail/Withdrawn versus Pass/Distinction). Its score is uncalibrated. It is not an official grade, a calibrated probability of failing in this school, or a basis for automatic SMS/interventions. Final-grade transmutation is independent of this submission-only mapping and remains subject to the existing confirmed grading policy.

## Storage, deployment and recovery

Additive migration `academic.0017_early_warning_preparation` has been applied to the local MySQL database. It adds only:

- `academic_earlywarningsourcestate`: timestamped source payload, permanent IDs, submission evidence and integrity seal.
- `academic_earlywarningfeaturesnapshot`: seven derived inputs with cutoff, roster link, mapping/model/contract hashes and source provenance.
- `academic_earlywarningmodelprediction`: future verified worker output tied to a frozen input and model version.

These are evidence/input/output records, not duplicate student or grade tables. Existing 42 table contents were checked against the protected pre-change manifest; all original rows matched after excluding the new migration/content-type/permission metadata. All 12 saved trained-model artifact hashes and the final contract hash matched their original values.

Normal Django writes cannot update/delete sealed evidence. Direct database administration can bypass application write restrictions; the next integrity check then refuses altered content. Preserve the existing `.env` and stable Django signing key when restoring backups. Use `SECRET_KEY_FALLBACKS` for an intentional supported key rotation; do not discard old verification keys while retained evidence depends on them.

The pre-change SQL backup and verification manifests are in protected `private_media/.maintenance/`, hidden from Explorer. The legacy-app rename command now recognizes the migration state of older backups: convert the old app label first, then apply newer migrations normally. It does not expect the new evidence tables to exist in a backup from before migration 0017.

Django imports no ML libraries. The trusted worker uses `ml_training/.venv` and rejects absent runtimes, changed package checksums, malformed results, mismatched model/thresholds, timeouts and unsupported features. Model replacement requires an explicit package/mapping review. No secret, identity, raw score or teacher feedback is sent to the worker.

`EARLY_WARNING_INTEGRATION_ENABLED = False` remains in the main settings. There is **no live prediction URL or prediction button**. A tested future service can score a frozen input once activation is separately requested. Changing the flag alone does not connect the web interface.

The existing Teacher/Guidance sample Early Warning displays remain previews, not outputs from this adapter. During the next authorized integration step, the live results view must use saved verified outputs and replace or clearly separate those preview cases. This preparation does not activate them as real student predictions.

## Verification completed

- Full workflow/security suite: **480 tests passed** using the isolated test settings.
- Mapping parity with the original training code: 0, 1 and 2 observed submissions, with missing timing retained correctly.
- Real isolated-model roundtrip using in-memory school fixtures; no live learner was scored.
- Role, assignment-revocation, CSRF, client-input tampering, duplicate-freeze, stale data, archive/transfer, cutoff-timezone, unavailable-history, outside-reference and worker-failure checks.
- Local database audit: 1 current source state, 0 frozen inputs, 0 predictions, integration disabled.
- Browser layout checks: 15 combinations across five Principal/Teacher states at widths 1366, 900 and 390; no JavaScript/resource errors or horizontal page overflow. Ready-state screenshots use isolated test fixtures, not live learner predictions.
- `manage.py check`: no issues; `makemigrations --check --dry-run`: no changes; `migrate --plan`: no pending operations.
- Application root HTTP 200; direct Apache access to the model contract and worker HTTP 403.

The next separately authorized step is to connect eligible frozen inputs to the existing Early Warning results interface, with research labels, safe empty states and these same permission/data gates. Eligible live history is still required before that interface can display an actual school-record prediction.
