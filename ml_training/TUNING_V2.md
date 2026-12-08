# Version 2: limited, reproducible tuning round

This is further research training, not authorization or evidence for deployment. The original experiment, models and reports remain preserved.

## Protocol fixed before the version-2 benchmark evaluation

- Same source dataset, day-56 eligibility rules and later Fail/Withdrawn outcome.
- Primary submission-only inputs gain on-time completion rate, average submission delay and span between early submissions. No later records or score availability enter those primary inputs.
- Secondary experiment adds the same assumption-dependent mean score; OULAD still has no publication timestamp. It cannot replace the primary automatically.
- Eligible 2013 students are split into model-development and threshold-selection sets, with no shared student IDs.
- Select model settings by three-fold grouped CV average precision **within the development partition only**.
- Fit the selected candidate on that development partition only. Choose a threshold maximizing F1 using the separate threshold-selection partition. Resolve exact F1 ties by higher precision, then higher threshold. This is a research objective, not an approved school cost function.
- Freeze the pipeline and threshold. Do not refit on threshold-selection records, to avoid changing the score scale after threshold selection.
- Evaluate once on the **already inspected** unseen-student 2014J benchmark. Report it as a reused benchmark, not a fresh independent acceptance test. No benchmark metric is used to change settings or choose thresholds.
- Display default-0.5 versus validation-selected thresholds and the alert-rate/precision/recall tradeoff. Improvements in recall may increase false alerts; no metric is hidden.

Model candidates use built-in scikit-learn estimators. There are no new Django dependencies, school records or ML integrations.

## Why more training does not establish school readiness

Repeated optimization on a known benchmark can overfit that benchmark. OULAD describes UK university online-course outcomes and does not supply Philippine K-12 outcomes or physical attendance. A better research result is not proof that school predictions are accurate, calibrated or actionable.

Before a school validation study, define and document:

1. The school's later academic outcome and the earlier observation cutoff.
2. Anonymized linked historical assessments with scores/maxima, due dates, actual submission dates, grade-availability timestamps, and later confirmed outcomes. Missing outcomes remain missing.
3. Independent school students/cohorts that were not used in model/threshold development.
4. Feature mapping and support rules, including insufficient history and no assessments due.
5. School-approved acceptable missed cases, false alerts and staff review workload; no universal accuracy percentage is presumed sufficient.
6. Validation of those requirements and separate authorization for integration.

No local school data are fabricated. Nothing here automatically labels EduGuard students, changes grades, sends notifications, or changes interventions.

Open **oulad_model_improvement.ipynb** for this round. Outputs are in **output/tuning_v2/**; **TUNING_V2_RESULTS.md** describes the executed results. The first notebook and `output/training_results.json` still describe version 1.

References: [scikit-learn threshold tuning](https://scikit-learn.org/stable/modules/classification_threshold.html), [model-selection evaluation guidance](https://scikit-learn.org/stable/auto_examples/model_selection/plot_nested_cross_validation_iris.html).
