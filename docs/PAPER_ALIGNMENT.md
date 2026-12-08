# Grade and attendance alignment — 17 November 2026

## Current authorized research scope

On 17 November the user authorized (1) activation of a verified applicable DepEd policy while retaining historical grades, and (2) an honestly disclosed public-data research presentation. Both are implemented. See the [complete testing/presentation guide](RESEARCH_PRESENTATION.md), [executed Jupyter notebook](../ml_training/attendance_grade_research.ipynb) and [policy verification](DEPED_2026_POLICY.md).

The new real UCI model uses **absence count + prior/current grade percentages**. It predicts whether the source final-grade percentage is below 75, with 95.38% accuracy versus an 80.00% dummy baseline on 130 held-out source records. Its absence accumulation dates are unverified; the source's 0–20 grades multiplied by 5 are not DepEd transmuted grades. It is restricted to registered research replays and personal test SMS. It is not a school-validated or verified prospective predictor of the exact future DepEd subject-grade-below-75 target.

The current class uses real database relationships, reviewed simulated attendance, saved assessments, actual frozen-model inference, persistent results, referrals and the same deduplicated SMS/Guidance workflow. Synthetic presentation inputs are **not** training data or observed school outcomes. The earlier OULAD artifacts/results/cases remain unchanged. No ordinary school record is automatically converted into a research example.

The following describes the original requirement and the preparation gates that remain relevant to the **exact future DepEd outcome**, rather than blocking the approved research presentation.

The Chapter 1 definitions of Artificial Intelligence and Academic Early-Warning
Indicators specify analysis of **grades and attendance**. The existing frozen
OULAD model instead uses seven submission-history features and predicts OULAD
Fail/Withdrawn versus Pass/Distinction. Its working inference/case/SMS connection
is technical integration of that narrower model, not completion of the paper's
grade-and-attendance requirement.

The user confirmed the revised target: **subject grade below 75 in the immediately
following grading period**, using prior available attendance and academic records.

## Completed preparation

- **Attendance → Review daily attendance** for Principal and assigned Teachers.
  Choose **Section**, **Date**, then **Load attendance review**. Verify **Day
  classification**, each student status, **Basis / correction note**, and the
  confirmation checkbox. **Save attendance review** retains a sealed revision.
  Existing QR timestamps, scans and SMS are not rewritten or sent by this form.
- A missing QR scan starts as **Unknown / not reviewed**, never automatic absence.
  Non-school/suspended days contribute no attendance denominator. The period's
  dates must be explicitly classified; weekends and holidays are not guessed.
  A verified absence contradicting a saved QR visit is rejected.
- Numeric academic evidence is captured when class results are saved. Existing
  records can be captured through the scoped readiness page. The actual capture
  time is recorded now; historical knowledge is never invented. Initial Grades,
  subject grades, completeness, components, policy and student IDs are retained.
- **Early Warning → Grade & attendance readiness** shows the source class record,
  next period, reviewed attendance, numeric-grade evidence, remaining data issues
  and the separate model-training requirement. **Export readiness JSON** exports
  the same scoped facts without predictions or SMS.
- The isolated Jupyter/terminal training entry validates the actual future target,
  grade scale, source provenance, time ordering and independent student groups.
  It produces genuine run metrics only after valid records are supplied.

## Remaining gates for exact future DepEd-grade prediction

1. The verified DO 015 s.2026 transition table is now configured in a scoped new
   version after approval. Existing class records keep their original policy;
   intentional adoption/finalization is still required for official subject-grade
   evidence. Provisional Initial Grades cannot be relabeled as official outcomes.
2. No reviewed public dataset has yet passed the full timing/scale/target contract.
   The separate UCI model's source-data metrics do not satisfy this exact-target
   timing/scale contract. A public dataset is allowed; it need not originate
   from the client school.
3. The new attendance reviews/academic observations must accumulate truthful
   source evidence before their prediction cutoff. Existing old records cannot
   acquire past observation timestamps retroactively.
4. After real training/evaluation, a reviewed matching model version must be
   integrated, with a complete UI rehearsal: Teacher records → real inference →
   saved result → case → authorized SMS → Guidance update → export/persistence.

The old registered test record and its accepted SMS are historical evidence for
the submission model. Repeating its analysis reuses saved results and does not
ring the phone again. Do not delete history or disable deduplication for a demo.

## Dataset review findings

These are candidates/references, not newly accepted training sources:

- [OULAD](https://archive.ics.uci.edu/dataset/349/open+university+learning+analytics+dataset):
  the current model's contract has no physical attendance or numeric-grade input,
  and its outcome is university Fail/Withdrawn, not next-period subject grade <75.
- [Student Performance Metrics](https://data.mendeley.com/datasets/5b82ytz489/1):
  describes survey attendance, previous performance and cumulative GPA. Its
  documented variables do not establish the required future 0–100 subject outcome.
- [Iraqi Student Performance](https://data.mendeley.com/datasets/smgx6s5pwr/1):
  includes semester marks, but describes attendance as Poor/Good/Vgood, not
  reviewed daily-school counts. That category must not be invented from QR logs.
- [Heterogeneous institutional monitoring](https://data.mendeley.com/datasets/ct3ps2pjhz/1):
  documents monthly attendance and individual assessment data; actual downloadable
  linked files, consecutive same-subject outcomes, timing and grade-scale mapping
  still require verification. Its reported retrieval accuracy is not EduGuard ML accuracy.

The original frozen training report is a record of an earlier research phase;
its wording about integration at that time is not a current deployment report.
Do not edit frozen artifacts just to change that historical text.
