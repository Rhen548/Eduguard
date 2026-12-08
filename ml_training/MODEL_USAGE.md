# OULAD standalone prototype scoring

OULAD remains the confirmed research dataset. This prepares an offline scoring contract without touching Django or requiring a new dataset. It is not a web integration and does not automatically change school records or create interventions.

## Frozen final research candidate

Final training/evaluation results are in **final_model/REPORT.md** and **oulad_final_evaluation.ipynb**. The final model is separate from the preserved default version-2 model.

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\research_predict.py ml_training\final_model\example_input.json --final
```

`--final` uses **final_model/contract.json** and the pinned final artifact. Omitting it retains the previous default prototype behavior. The final example is an actual held-out OULAD feature vector; it is not an EduGuard student. Read-only verification is available through `final_evaluation.py --verify` using the research interpreter.

## See the trained outputs

1. Open **ml_training/oulad_model_improvement.ipynb** in VS Code.
2. Read sections **6** and **7** for version-2 results and charts. Saved outputs are already visible.
3. For the separate temporal transfer study open **oulad_temporal_check.ipynb**. It uses 2013B-only development and later 2014B evaluation, not the version-2 pipeline with overlapping 2013J training outcomes.

## Run one actual OULAD example

The example file is generated from a real held-out OULAD registration, not an invented EduGuard student. It contains the seven aggregate inputs computed from the source tables using the same cutoff rules as training. `source_context` documents that origin but is not a model input.

From the project root in the VS Code Terminal:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\research_predict.py ml_training\examples\oulad_input.json
```

The returned JSON reports `research_prediction`, `uncalibrated_model_score`, the research threshold and any out-of-reference-range warnings. A higher score is not a validated probability of school failure. `research_only` is always true; no automatic school action is performed.

## Input rules

Use `model_contract.json` for the exact feature names/order, frozen model checksum and observed reference ranges. Provide numbers or `null`, never fabricated zeros for unknown timing.

- `cutoff_day` must equal 56; another cutoff needs its own training/validation.
- Completed/due counts must be nonnegative integers with completed no larger than due.
- Completion rate must equal completed divided by due.
- On-time completion rate cannot exceed completion rate.
- With no submissions, timing inputs remain null.
- With one submission, the span is null; with two or more, it is a nonnegative number.
- With no assessments due, the function returns `not_scored_no_assessments_due` and no model score or label.
- Invalid/inconsistent values are rejected. Valid values outside the observed reference ranges are explicitly flagged, not silently clipped.

The checksum detects an accidental artifact change; it is not an external authenticity signature. Only the locally generated trusted version-2 model is loaded. Version 1/2 and the separate temporal-study models remain separate artifacts.

## Before connecting a website

The backend will still need to compute these aggregates from actual records with dates, supported eligibility and the agreed observation cutoff. Do not populate these inputs with arbitrary values, convert PISA scores into school grades, use student IDs as predictors or call the output a school-validated risk percentage. The initial integration should visibly identify OULAD research outputs and retain human review.

The user chose OULAD for the prototype, so further prototype development can proceed with this documented scope. Separate authorization is still needed before changing the existing website's behavior.
