# OULAD Jupyter training results

Research prototype only. UK university assessment data; no EduGuard integration or school validation.

Train: 10,367 registrations from 2013. Test: 7,430 unseen-student 2014J registrations. Cutoff: day 56. No student overlap.

Target: later Fail/Withdrawn versus Pass/Distinction. Withdrawal is not equivalent to academic failure.

| Experiment | Selected model | Accuracy | Precision | Recall | F1 | ROC AUC | AP |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| primary_submission_only (selected) | Random Forest | 72.14% | 73.03% | 38.82% | 0.5069 | 0.6384 | 0.6103 |
| primary_submission_only (baseline) | Dummy baseline | 63.11% | 0.00% | 0.00% | 0.0000 | 0.5000 | 0.3689 |
| secondary_score_assisted (selected) | Random Forest | 70.82% | 60.21% | 61.66% | 0.6092 | 0.7451 | 0.6790 |
| secondary_score_assisted (baseline) | Dummy baseline | 63.11% | 0.00% | 0.00% | 0.0000 | 0.5000 | 0.3689 |

Primary confusion matrix: 1064 true non-success flags, 1677 missed non-success outcomes, 393 false alerts and 4296 correctly unflagged successes.

The secondary experiment assumes scores were published by the cutoff, which cannot be verified. It must not silently replace the primary.

No school readiness is claimed. Review the notebook, subgroup/module breakdowns and false alerts. Agree the school target/cutoff and validate actual timestamped school records before considering integration.

Source: https://archive.ics.uci.edu/dataset/349/open+university+learning+analytics+dataset ; CC BY 4.0. See README.md and data/oulad/source_metadata.json for attribution.
