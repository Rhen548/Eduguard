# Approved prediction target

Approved on 16 November 2026: predict **the same student's subject grade below
75 in the immediately following grading period**, using only information known
before that period begins. This replaces neither saved grades nor teacher judgment.

Candidate inputs are verified daily-school-attendance rate and the finalized
current-period subject grade. The source grade already reflects the configured
Written Works / Performance Tasks / Examination computation. Component scores
are retained in academic evidence, but are not arbitrarily added as predictors
without a matching training source. Current project weights remain 20/50/30 for
Grades 4–10. Initial Grades are not substituted for official subject grades.

## Status

**Preparation implemented; no new model trained or selected for integration.**
The existing OULAD package remains unchanged and submission-only. Its accuracy
does not describe this new target. No attendance values are fabricated or joined
to unrelated students merely to make an existing dataset look compatible.

School-provided training data is not a prerequisite imposed by this workflow.
A properly documented public dataset is acceptable. It must still supply actual
temporally ordered attendance, subject grades and later outcomes. Unknown
attendance timing, a different grading scale, dropout labels, and missing future
grades cannot be silently converted into the approved target.

## Source requirements

- Stable anonymized student and subject keys across consecutive periods.
- Documented school-day attendance denominator with actual present/absent counts.
  Online activity, submission completion, and lecture participation are not
  automatically equivalent to school QR attendance.
- Finalized 0–100 subject grades and a justified grade-scale reference.
- Actual observation timestamps before prediction cutoff for predictors;
  next-period outcome known later. Timestamps must come from the source, not
  generated to pretend retrospective data was prospectively observed.
- Original source URL, license, population, timing evidence and dataset checksum.
- Enough independent students and both below-75 / at-least-75 outcomes.

`records.template.csv` contains headers only. `manifest.template.json` is
deliberately incomplete and fails validation; it is not approved provenance.
Do not set its verification flags merely to make training run.

## Jupyter / terminal

Open `grade_attendance_preparation.ipynb`, selecting **ml_training/.venv** as the
kernel. Set the paths to the verified CSV and completed source manifest, then run
validation before training. The notebook prints actual results, never placeholders.

From the project root:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_grade_attendance.py --data ml_training\grade_attendance\records.csv --manifest ml_training\grade_attendance\source_manifest.json --validate-only
```

When source validation passes:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_grade_attendance.py --data ml_training\grade_attendance\records.csv --manifest ml_training\grade_attendance\source_manifest.json
```

Each completed run receives a new ID and folder under `grade_attendance/runs/`.
It writes `REPORT.md`, `results.json`, the reviewed manifest and a new model.
Accuracy, recall, precision, F1, ROC AUC, average precision, false alerts and missed
outcomes are reported against a dummy baseline. Student groups do not cross
train/validation/test partitions. The validation set selects the threshold;
the test set is not used to select model settings. Repeatedly inspecting one test
set does not create independent evidence.

No run changes the Django database, SMS routing, old model, or deployed model
selection. Integration requires a separate review of the actual source mapping,
metrics, uncertainty and the connected interface. A high accuracy alone is not
an integration approval.
