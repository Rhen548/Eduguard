# Final OULAD training and evaluation report

**Status: training/evaluation completed for the defined OULAD research prototype. No integration performed.**

## Frozen candidate

- Source run: `20261113_211916_705867_e49d42`.
- Model: `histgb`; exact settings are retained in `config.json` and `selection.json`.
- CV average precision: 0.762522; fold standard deviation: 0.007049.
- Selected by development CV AP before benchmark evaluation; the tiny lead over leaf 40 is not a significant-superiority claim.
- Frozen validation-selected threshold: 0.460024670.
- No retraining, refitting or threshold changes during final evaluation.

## Evaluation

Development: 7,775; separate threshold selection: 2,592; reused 2014J benchmark: 7,430. Student IDs are disjoint across partitions.

| Partition | Model/threshold | Accuracy | Precision | Recall | F1 | ROC AUC | AP | False alerts | Missed outcomes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| validation_threshold_selection | histgb/frozen_validation_F1 | 72.76% | 67.29% | 64.87% | 0.6606 | 0.7801 | 0.7565 | 334 | 372 |
| validation_threshold_selection | histgb/reference_0.5 | 72.99% | 68.49% | 62.80% | 0.6552 | 0.7801 | 0.7565 | 306 | 394 |
| validation_threshold_selection | Dummy baseline/baseline_0.5 | 59.14% | 0.00% | 0.00% | 0.0000 | 0.5000 | 0.4086 | 0 | 1059 |
| reused_2014J_benchmark | histgb/frozen_validation_F1 | 70.59% | 59.64% | 62.75% | 0.6116 | 0.7332 | 0.6667 | 1164 | 1021 |
| reused_2014J_benchmark | histgb/reference_0.5 | 70.86% | 60.71% | 59.58% | 0.6014 | 0.7332 | 0.6667 | 1057 | 1108 |
| reused_2014J_benchmark | Dummy baseline/baseline_0.5 | 63.11% | 0.00% | 0.00% | 0.0000 | 0.5000 | 0.3689 | 0 | 2741 |

**Validation is used to choose the threshold; the benchmark is reused. These are not new independent acceptance-test results.**

The frozen research threshold flags 1,720 actual non-success registrations, misses 1,021, and generates 1,164 false alerts. These errors must remain visible in any prototype demo.

## Prediction checks

- All 7,430 benchmark feature vectors passed schema/consistency validation.
- 13 representative rows matched standalone scoring to direct pipeline output.
- All 7,430 exported predictions matched the frozen reloaded model.
- No assessments due produces an explicit unscored result, not a fabricated grade.
- No submissions preserves missing timing; invalid, non-finite or contradictory values are rejected.
- The previous default version-2 scorer remains unchanged. Use `research_predict.py --final` to explicitly choose this final package.

## What is complete and what remains

The research training/tuning phase can close. The selected model, preprocessing, threshold, feature contract, source provenance and reports are frozen and technically checked. This is not a claim that a particular accuracy number makes the model universally reliable.

The next stage is separately authorized technical integration work: map existing gradebook/assessment/submission fields into the same cutoff aggregates, handle unsupported/missing history, preserve role permissions, visibly label research outputs and test the connected workflow. That work is not performed here.

OULAD remains the chosen public training dataset. No school-provided training dataset is required to continue this defined research prototype. No Philippine K-12 validation or school-failure probability is claimed.

## Backend mapping review (read-only; not implemented)

| Research input/source | Existing EduGuard fields and required handling |
| --- | --- |
| Observation anchor/cutoff | GradingPeriod.start_date/end_date exist but are optional. Do not guess an anchor or run before the trained day-56 cutoff. |
| Assessment opportunities | GradeAssessment.assessment_date/due_date. Apply supported categories and due-by-cutoff rules; class assignments and later edits require explicit handling. |
| Submitted work | GradeScore.submitted_on/recorded_at. Missing date does not prove an unsubmitted assignment; late encoding and historical reconstruction require a defined rule. |
| Identity/cohort | GradeEnrollment links the permanent Student to the Gradebook. Preserve subject, section, period and student identity boundaries. |
| Not model inputs | No QR attendance, official grades, student identity or demographics are used as predictors. Banked-credit behavior is dataset-specific and needs a documented school-side equivalent or inapplicability rule. |

## Limitations

- UK university online-course outcomes, not DepEd grades.
- Fail and Withdrawn are distinct original outcomes; neither is a school diagnosis.
- Validation is used for threshold selection; benchmark has been reused.
- No significant superiority is claimed for tiny CV differences.
- Metrics are per registration and can be correlated within students.
- Model scores are uncalibrated; no automatic school actions.
- Moderate recall/precision and substantial false alerts/misses remain.
- Backend aggregation is not implemented; no web feature or database change.

Source: [UCI OULAD](https://archive.ics.uci.edu/dataset/349/open+university+learning+analytics+dataset), CC BY 4.0. See source_metadata.json for attribution and downloaded-file hashes.

No Django modules, database records, grades, login functionality, permissions or website pages were modified.
