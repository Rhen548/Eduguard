# Attendance and grades research model

Cortez, P. (2008). Student Performance. UCI Machine Learning Repository.
https://archive.ics.uci.edu/dataset/320/student-performance

**Scope: authorized research demonstration, not a school-validated predictor.**

Target: G3 * 5 < 75; source-grade percentage, not DepEd report-card grade
Features: absence_count, previous_grade_percent, current_grade_percent

| Metric | Held-out model | Dummy |
| --- | ---: | ---: |
| accuracy | 0.9538 | 0.8000 |
| balanced_accuracy | 0.9423 | 0.5000 |
| precision | 0.9804 | 0.8000 |
| recall | 0.9615 | 1.0000 |
| f1 | 0.9709 | 0.8889 |
| roc_auc | 0.9745 | 0.5000 |
| average_precision | 0.9929 | 0.8000 |
| false_alerts | 2.0000 | 26.0000 |
| missed_outcomes | 4.0000 | 0.0000 |
| true_positive | 100.0000 | 104.0000 |
| true_negative | 24.0000 | 0.0000 |

## Limitations

- The source does not date absence accumulation; prospective early-warning performance is not established.
- Portuguese secondary-school marks are not interchangeable with DepEd transmuted grades.
- This model is restricted to explicitly registered research presentation records and authorized test SMS.
- The approved future DepEd subject-grade-below-75 target remains a separate unvalidated scope.

One course is used to avoid the overlapping students across Math/Portuguese. Candidate selection uses training CV; threshold selection uses validation. Held-out rows are excluded from fitting. Repeatedly tuning against this test set would reuse the benchmark.
