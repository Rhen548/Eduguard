# Confirmed research scope

The user explicitly chose **OULAD as the dataset for EduGuard's emerging-technology research prototype**. Work can continue on OULAD without requesting a school dataset as a condition of further prototype development.

The permitted claim is an OULAD-trained research prototype. No result establishes Philippine K-12 validation or school-specific risk probabilities. This limitation is documented rather than silently relabeling the dataset or its outcomes. User choice of a research dataset does not make its university labels equivalent to school grades.

The standalone scoring contract is prepared inside `ml_training` only. It neither modifies the website nor imports students, grades, attendance or interventions into Django. A later request to integrate can connect this research model with explicitly documented feature mapping and research-only output labeling; it does not require inventing historical school labels.

## Additional temporal validation

`oulad_temporal_check.ipynb` evaluates a separate retrospective study: model development/threshold selection from 2013B only, and evaluation on previously unused 2014B registrations from students not in 2013B. Training-course end bounds must precede the later observation cutoff. Version 2 must **not** be evaluated as if historically available at that earlier cutoff because its 2013J training includes overlapping later outcomes.

This study does not automatically replace the version-2 prototype model based on benchmark results. It examines temporal transfer, including modules not seen in the earlier cohort. The selected model/threshold are frozen before evaluation, and the test is not repeatedly tuned.

## Standalone scoring

`research_predict.py` scores only the trusted version-2 submission-only artifact, pinned by SHA-256 in `model_contract.json`. The threshold is the existing research-validation F1 threshold; it is not a school intervention policy. Inputs must already have been computed at the trained day-56 cutoff using the documented assessment rules. Full backend aggregation remains a separate integration task.

Following final evaluation, explicit `--final` scoring additionally supports the separately pinned **final_model/contract.json** package. The final candidate was selected by development CV AP, frozen before the final reused-benchmark evaluation, and not refitted or tuned afterward. The original default scorer and all training runs remain preserved. The final report closes the defined research training phase; integration work remains separate.

Missing time information stays missing; unsubmitted work is not assigned a zero grade. No assessments due returns an explicit unscored result. Invalid or contradictory feature vectors are rejected. Scores are uncalibrated model scores, not percentages of school failure. No automatic interventions or notifications are produced.
