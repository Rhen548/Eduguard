# EduGuard ? OULAD early-warning research in Jupyter

This replaces the previous generic CSV and PISA experiments. **No Django integration or database changes are performed.** The isolated research environment is reused; the main Django environment and requirements are unchanged.

## Final frozen research candidate

Final evaluation is complete for this defined OULAD experiment. Open **oulad_final_evaluation.ipynb** to read saved outputs and **final_model/REPORT.md** for the final report. **final_model/model.joblib** is a byte-identical copy of the selected trained run; its preprocessing, threshold and feature contract are frozen. No fitting or benchmark-based changes were made during final evaluation. The package is not integrated, and moderate source-domain performance is not a school-validation claim.

Read-only verification:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\final_evaluation.py --verify
```

Explicit standalone final-model example:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\research_predict.py ml_training\final_model\example_input.json --final
```

Without `--final`, the earlier default version-2 prototype scorer is preserved. New training runs do not overwrite or silently replace this frozen final package. See the report's backend-mapping review for the separate next phase; no website or database integration was performed.

## Train yourself and see accuracy every run

Read **TRAINING_GUIDE.md**. Run `train_oulad.py` with the research interpreter for an actual Jupyter session with a fresh **runs/<run_id>/** folder. Use `show_training_results.py` for the latest completed results or add `--history` to compare runs without retraining. **oulad_train_session.ipynb** is the manual Jupyter template. Same data/settings normally reproduce the same result; repeated runs do not automatically improve accuracy. No integration is performed and no frozen model is replaced.

## Confirmed dataset and prototype interface

The user has confirmed **OULAD** as the research dataset. Prototype development continues on OULAD with that explicit scope. Read **RESEARCH_SCOPE.md**. **MODEL_USAGE.md** documents the validated standalone scorer, its actual OULAD example and the pinned **model_contract.json**. These are research artifacts, not a new web feature.

An additional **oulad_temporal_check.ipynb** evaluates 2013B-only development against a separate later 2014B cohort. It reports temporal-transfer limits and does not automatically replace the version-2 model based on test results.

## Latest research round: Version 2

Open **oulad_model_improvement.ipynb** for the latest model-settings/threshold tuning. Read **TUNING_V2_RESULTS.md** and **TUNING_V2.md**. New outputs are in **output/tuning_v2/**. The original notebook, models and `output/training_results.json` below remain **Version 1** and were preserved unchanged. Neither version is school-validated or integrated.

To reproduce Version 2 from the project root:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\run_notebook.py oulad_model_improvement.ipynb
```

## See the outputs in VS Code

1. Expand **ml_training** in Explorer.
2. Open **oulad_early_warning.ipynb**.
3. Read the saved outputs, particularly **6. Model comparison**, **7. Held-out results** and **8. Charts and predictions**. Viewing does not require retraining.
4. To reproduce, click **Select Kernel > Python Environments** and choose `ml_training/.venv/Scripts/python.exe` (display name **EduGuard ML Research**).
5. Run cells from top to bottom using **Shift+Enter**, or choose **Run All**. Only this research folder's outputs are overwritten.

## Why this dataset

OULAD has linked student/course identities, assessment deadlines, submission dates and eventual module outcomes. This supports an explicit observation cutoff and a later outcome, unlike the previously inspected files. Downloaded directly from [UCI](https://archive.ics.uci.edu/dataset/349/open+university+learning+analytics+dataset); license **CC BY 4.0**. Source/fingerprints are in `data/oulad/source_metadata.json`.

Citation: Kuzilek, J., Hlosta, M., & Zdrahal, Z. (2015). *Open University Learning Analytics dataset*. UCI Machine Learning Repository. DOI: [10.24432/C5KK69](https://doi.org/10.24432/C5KK69). Dataset paper: [10.1038/sdata.2017.171](https://doi.org/10.1038/sdata.2017.171).

**This is UK university online-course data, not Philippine K-12 school data.** It is a defensible research candidate for assessment-completion monitoring, not proof of accuracy for EduGuard students. It has no QR attendance feature. No foreign grade scale is converted into DepEd grades.

## Target and cutoff

Among registrations active at **day 56** with at least one non-banked TMA/CMA assessment due by then, predict eventual **Fail or Withdrawn (1)** versus **Pass or Distinction (0)**. Withdrawal and failing are different reasons for non-success; neither prediction is a school diagnosis or a school-approved Pass/Fail rule. Registrations already withdrawn by day 56 and registrations with no non-banked assessment opportunities are outside this experiment's scope.

### Primary experiment: submissions only

Use assessment opportunities, submissions observed by the cutoff, completion rate and time since last qualifying submission. Unsubmitted work does not receive a fabricated zero grade. Prior banked credits are removed from the due-assessment denominator, not treated as missing new work. Missing last-submission time remains missing with a training-fold-fitted imputation indicator. No final outcome, future withdrawal date, demographic variable, student/course identity or later assessment is a predictor.

### Secondary experiment: score-assisted sensitivity analysis

Add the mean of available scores for qualifying submissions. **Score-publication dates are absent** from OULAD, so this analysis assumes these grades were available by day 56. It cannot establish that assumption. It is kept separate from the primary model even if its metrics are better. Scores are not used to define submission completion.

## Evaluation

Train on eligible **2013B/2013J** registrations. Test on **2014J** registrations belonging to students absent from training. **2014B is not used**, avoiding overlapping-course timing between 2013J completion and a 2014B cutoff. Conservative course-start/end bounds are checked before fitting. Student IDs are grouped in five-fold training cross-validation and never overlap across train/test.

Compare Dummy baseline, Logistic Regression, Decision Tree and Random Forest for each feature set. Choose the learned candidate by mean training-CV average precision; no model or threshold is selected from test results. Threshold remains 0.5. Report precision, recall, F1, balanced accuracy, average precision, ROC AUC, confusion matrices, outcome subgroups and module breakdowns. Metrics are per registration, not independent per-person population estimates; no causal effects or confidence intervals are claimed.

## Files and outputs

- `oulad_features.py`: validated cutoff-based feature construction.
- `oulad_early_warning.ipynb`: executed notebook with explanations, tables and charts.
- `output/training_results.json`: source, protocol, cohort counts, limitations and metrics.
- `output/cross_validation.csv`, `holdout_metrics.csv`, `module_metrics.csv`, `outcome_recall.csv`.
- `output/holdout_predictions.csv`, `split_assignments.csv`, `evaluation.png`.
- `output/oulad_submission_research.joblib`: selected **primary** pipeline.
- `output/oulad_score_assisted_research.joblib`: separate assumption-dependent sensitivity pipeline.
- `RESULTS.md`: readable summary generated from actual executed results.

No artifact is approved for school decisions or deployment. Before integration, agree the school's target/cutoff, map timestamped school assessments, validate on independent historical school outcomes, review false alerts and missed cases, and obtain separate authorization to integrate.

## Optional terminal commands

From the project root:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\run_notebook.py
```

To recreate the separate environment:

```powershell
py -m venv ml_training\.venv
.\ml_training\.venv\Scripts\python.exe -m pip install -r ml_training\requirements.lock.txt
```

Use your own saved research artifacts only; joblib deserialization is not safe for untrusted model files.
