# Version 2 tuning results

Research only. No integration. Old 2014J benchmark is reused; it is not fresh independent school validation.

Development: 7,775 registrations. Separate threshold selection: 2,592. Reused benchmark: 7,430. No student overlap between those partitions.

| Version | Experiment | Threshold | Accuracy | Precision | Recall | F1 | False alerts | Missed outcomes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v2 | primary_submission_only (default_0.5) | 0.5000 | 70.90% | 60.76% | 59.65% | 0.6020 | 1056 | 1106 |
| v2 | primary_submission_only (validation_F1) | 0.4591 | 70.03% | 58.64% | 63.66% | 0.6105 | 1231 | 996 |
| v2 | secondary_score_assisted (default_0.5) | 0.5000 | 71.48% | 60.53% | 65.23% | 0.6279 | 1166 | 953 |
| v2 | secondary_score_assisted (validation_F1) | 0.4549 | 70.94% | 59.07% | 69.17% | 0.6372 | 1314 | 845 |
| v1 | primary_submission_only (original_0.5) | 0.5000 | 72.14% | 73.03% | 38.82% | 0.5069 | 393 | 1677 |
| v1 | secondary_score_assisted (original_0.5) | 0.5000 | 70.82% | 60.21% | 61.66% | 0.6092 | 1117 | 1051 |

The primary model uses submissions/timing only. Secondary score-assisted results assume grades were known by cutoff; no publication timestamps prove this.

Thresholds were selected on separate 2013 validation records by F1, with pipelines frozen before the reused benchmark. No model refitting or benchmark-driven threshold changes occurred.

Version 1 artifacts are preserved byte-for-byte. Version 2 uses a different development protocol and feature set; no statistical significance or causal improvement is claimed.

Still pending: independent school historical data, timestamped feature mapping, school-approved target/cutoff and alert tradeoffs. Repeated training on the same dataset cannot replace those requirements.

Open oulad_model_improvement.ipynb for all tables and charts. Original notebook/results remain version 1.
