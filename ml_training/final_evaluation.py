"""Freeze/evaluate existing research artifacts only; never fits a model."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import copy
import hashlib
import json
import shutil

import joblib
import numpy as np
import pandas as pd
from training_session import BASE, prepare_data, metrics, write_json
from oulad_tuning_features import EXTENDED_PRIMARY
from research_predict import score_payload, validate_payload

FINAL = BASE / 'final_model'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze_candidate():
    if FINAL.exists():
        raise ValueError('Final package already exists. Use --verify; it will not be overwritten.')
    data = prepare_data()
    eligible = []
    for path in sorted((BASE / 'runs').glob('*/results.json')):
        result = json.loads(path.read_text(encoding='utf-8'))
        status = json.loads((path.parent / 'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'completed' or result['config']['features'] != 'submission-only':
            continue
        if result['features'] != EXTENDED_PRIMARY or result['source']['file_sha256'] != data['source']['file_sha256']:
            continue
        if result['development_rows'] != len(data['dev']) or result['threshold_selection_rows'] != len(data['validation']):
            continue
        if any(result['code_sha256'][name] != digest(BASE / name)
               for name in ['oulad_features.py', 'oulad_tuning_features.py']):
            continue
        if digest(path.parent / 'model.joblib') != result['model_sha256']:
            raise ValueError('Candidate artifact checksum changed: ' + path.parent.name)
        cv = pd.read_csv(path.parent / 'cross_validation.csv')
        row = cv.loc[cv.model.eq(result['selected_model'])].iloc[0]
        eligible.append({'run_id': path.parent.name, 'model': result['selected_model'],
                         'mean_cv_average_precision': float(row.cv_average_precision),
                         'cv_ap_std': float(row.cv_ap_std), 'config': result['config'],
                         'threshold': result['threshold'], 'artifact_sha256': result['model_sha256']})
    if not eligible:
        raise ValueError('No compatible completed submission-only candidate')
    # Benchmark/validation accuracy is deliberately not consulted for selection.
    selected = max(eligible, key=lambda row: row['mean_cv_average_precision'])
    origin = BASE / 'runs' / selected['run_id']
    artifact = joblib.load(origin / 'model.joblib')
    if artifact['features'] != EXTENDED_PRIMARY or artifact['cutoff_day'] != 56:
        raise ValueError('Unsupported selected artifact schema/cutoff')
    if artifact['threshold'] != selected['threshold']:
        raise ValueError('Selected threshold differs from frozen source')
    FINAL.mkdir(exist_ok=False)
    shutil.copyfile(origin / 'model.joblib', FINAL / 'model.joblib')
    shutil.copyfile(origin / 'config.json', FINAL / 'config.json')
    write_json(FINAL / 'source_run_results.json', json.loads((origin / 'results.json').read_text(encoding='utf-8')))
    write_json(FINAL / 'selection.json', {
        'frozen_at_pht': datetime.now(ZoneInfo('Asia/Manila')).isoformat(),
        'rule': 'Highest mean development-only grouped CV average precision among compatible persisted submission-only runs; first run in ID order breaks exact ties.',
        'candidate': selected, 'all_compatible_runs': eligible,
        'benchmark_used_for_selection': False, 'retrained': False,
        'note': 'Small CV differences lie within fold variation; no significant superiority is claimed.',
    })
    contract = {'model_version': 'OULAD final research candidate / ' + selected['run_id'],
        'artifact': 'final_model/model.joblib', 'artifact_sha256': digest(FINAL / 'model.joblib'),
        'source_run': selected['run_id'], 'training_dataset': 'OULAD', 'cutoff_day': 56,
        'features': EXTENDED_PRIMARY, 'threshold': artifact['threshold'],
        'positive_outcomes': ['Fail', 'Withdrawn'], 'negative_outcomes': ['Pass', 'Distinction'],
        'reference_ranges': {name: {'min': float(data['dev'][name].min()),
                                   'max': float(data['dev'][name].max())} for name in EXTENDED_PRIMARY},
        'reference_partition': 'Model-development rows only',
        'scope': 'OULAD research prototype', 'school_validated': False,
        'automatic_school_action': False, 'integration_status': 'not integrated',
        'input_aggregation': 'Backend adapter not connected; same cutoff/feature rules are required.'}
    write_json(FINAL / 'contract.json', contract)
    return selected, data


def payload_from_row(row):
    return {'cutoff_day': 56, 'features': {
        name: None if pd.isna(row[name]) else int(row[name]) if name in EXTENDED_PRIMARY[:2] else float(row[name])
        for name in EXTENDED_PRIMARY}}


def prediction_checks(data, artifact):
    benchmark = data['benchmark']
    features = artifact['features']
    model = artifact['pipeline']
    score = model.predict_proba(benchmark[features])[:, list(model.classes_).index(1)]
    # Validate every benchmark input, not just the example.
    for _, row in benchmark.iterrows():
        _, supported = validate_payload(payload_from_row(row))
        if not supported:
            raise ValueError('Benchmark row unexpectedly outside assessment-opportunity scope')
    indices = set(range(min(10, len(benchmark))))
    for count in sorted(benchmark.early_submissions_completed.unique()):
        indices.update(np.flatnonzero(benchmark.early_submissions_completed.eq(count).to_numpy())[:3])
    for index in sorted(indices):
        output = score_payload(payload_from_row(benchmark.iloc[index]), use_final=True)
        if not np.isclose(output['uncalibrated_model_score'], score[index]):
            raise ValueError('Scorer differs from direct pipeline')
        expected = 'non_success' if score[index] >= artifact['threshold'] else 'success'
        if output['research_prediction'] != expected or not output['research_only']:
            raise ValueError('Wrong classification/labeling')
    sample = payload_from_row(benchmark.iloc[0])
    no_due = {'cutoff_day': 56, 'features': {name: None for name in features}}
    no_due['features'].update(early_assessments_due=0, early_submissions_completed=0)
    output = score_payload(no_due, use_final=True)
    if output['research_prediction'] is not None or output['status'] != 'not_scored_no_assessments_due':
        raise ValueError('No-assessments case was incorrectly scored')
    invalid = []
    for field, value in [('early_assessments_due', -1), ('early_assessments_due', True),
                         ('early_assessments_due', 1.5), ('early_completion_rate', float('nan')),
                         ('early_mean_submission_delay', float('inf')),
                         ('early_submissions_completed', 999)]:
        item = copy.deepcopy(sample); item['features'][field] = value; invalid.append(item)
    item = copy.deepcopy(sample); item['cutoff_day'] = 28; invalid.append(item)
    item = copy.deepcopy(sample); item['features']['early_mean_score'] = 90; invalid.append(item)
    item = copy.deepcopy(sample); del item['features']['early_assessments_due']; invalid.append(item)
    for item in invalid:
        try:
            score_payload(item, use_final=True)
        except ValueError:
            pass
        else:
            raise ValueError('Invalid input was accepted')
    no_submissions = {'cutoff_day': 56, 'features': {name: None for name in features}}
    no_submissions['features'].update(early_assessments_due=2, early_submissions_completed=0,
                                      early_completion_rate=0, early_on_time_completion_rate=0)
    output = score_payload(no_submissions, use_final=True)
    if not output['status'].startswith('scored'):
        raise ValueError('Valid no-submission case was rejected')
    contradictory = copy.deepcopy(no_submissions)
    contradictory['features']['days_since_last_submission'] = 0
    try:
        score_payload(contradictory, use_final=True)
    except ValueError:
        pass
    else:
        raise ValueError('Invented timing for missing submissions was accepted')
    default = score_payload(json.loads((BASE / 'examples/oulad_input.json').read_text()))
    if default['model_version'] != 'OULAD research v2 submission-only':
        raise ValueError('Existing default prototype behavior changed')
    return {'benchmark_vectors_validated': len(benchmark), 'sample_scorer_parity_rows': len(indices),
            'invalid_cases_rejected': len(invalid) + 1, 'no_assessments_unscored': True,
            'valid_no_submissions_scored_without_zero_grades': True,
            'default_v2_scorer_preserved': True}, score


def evaluate_frozen(data):
    selection = json.loads((FINAL / 'selection.json').read_text(encoding='utf-8'))
    selected = selection['candidate']
    if digest(FINAL / 'model.joblib') != selected['artifact_sha256']:
        raise ValueError('Final artifact changed after selection')
    artifact = joblib.load(FINAL / 'model.joblib')
    checks, score = prediction_checks(data, artifact)
    model, threshold = artifact['pipeline'], artifact['threshold']
    rows = []
    for partition, frame in [('validation_threshold_selection', data['validation']),
                              ('reused_2014J_benchmark', data['benchmark'])]:
        y = frame.academic_non_success.to_numpy()
        scores = model.predict_proba(frame[artifact['features']])[:, list(model.classes_).index(1)]
        for name, cut in [('frozen_validation_F1', threshold), ('reference_0.5', .5)]:
            rows.append({'partition': partition, 'model': selected['model'], 'threshold_type': name,
                         'threshold': cut, **metrics(y, (scores >= cut).astype(int), scores)})
        positive_prior = float(data['dev'].academic_non_success.mean())
        dummy = np.full(len(frame), positive_prior)
        rows.append({'partition': partition, 'model': 'Dummy baseline', 'threshold_type': 'baseline_0.5',
                     'threshold': .5, **metrics(y, (dummy >= .5).astype(int), dummy)})
    benchmark = data['benchmark']
    y = benchmark.academic_non_success.to_numpy(); prediction = (score >= threshold).astype(int)
    module_rows, outcome_rows = [], []
    for module in sorted(benchmark.code_module.unique()):
        mask = benchmark.code_module.eq(module).to_numpy()
        module_rows.append({'module': module, 'registrations': int(mask.sum()),
            'seen_in_development': bool(data['dev'].code_module.eq(module).any()),
            **metrics(y[mask], prediction[mask], score[mask])})
    for label in ['Pass', 'Distinction', 'Fail', 'Withdrawn']:
        mask = benchmark.final_result.eq(label).to_numpy()
        outcome_rows.append({'actual_outcome': label, 'registrations': int(mask.sum()),
            'flagged': int(prediction[mask].sum()), 'flag_rate': float(prediction[mask].mean())})
    export = benchmark[['code_module', 'code_presentation', 'id_student', 'final_result']].copy()
    export['predicted_non_success'] = prediction; export['uncalibrated_score'] = score
    export.to_csv(FINAL / 'predictions.csv', index=False)
    stored = pd.read_csv(FINAL / 'predictions.csv')
    if not np.allclose(stored.uncalibrated_score, score) or not np.array_equal(stored.predicted_non_success, prediction):
        raise ValueError('Export/reloaded pipeline parity failure')
    checks['export_pipeline_parity_rows'] = len(stored)
    for name, values in [('metrics.csv', rows), ('module_metrics.csv', module_rows), ('outcome_metrics.csv', outcome_rows)]:
        pd.DataFrame([{key: value for key, value in row.items() if key != 'confusion_matrix'}
                      for row in values]).to_csv(FINAL / name, index=False)
    result = {'dataset': 'OULAD', 'evaluated_at_pht': datetime.now(ZoneInfo('Asia/Manila')).isoformat(),
        'selection': selection, 'source': data['source'], 'data_audit': data['audit'],
        'development_rows': len(data['dev']), 'threshold_selection_rows': len(data['validation']),
        'benchmark_rows': len(benchmark), 'student_overlap': 0, 'metrics': rows,
        'module_metrics': module_rows, 'outcome_metrics': outcome_rows, 'prediction_checks': checks,
        'benchmark_status': 'Previously inspected OULAD cohort; reused, not fresh independent validation.',
        'training_phase': 'closed for this defined research experiment; no new fitting during final evaluation',
        'technical_package_status': 'frozen research model and offline scoring contract verified',
        'integration_status': 'NOT INTEGRATED', 'school_validation_claim': False,
        'next_phase': 'Review/backend feature mapping, research-output presentation and integration testing, if separately authorized.',
        'limitations': ['UK university online-course outcomes, not DepEd grades.',
                       'Fail and Withdrawn are distinct original outcomes; neither is a school diagnosis.',
                       'Validation is used for threshold selection; benchmark has been reused.',
                       'No significant superiority is claimed for tiny CV differences.',
                       'Metrics are per registration and can be correlated within students.',
                       'Model scores are uncalibrated; no automatic school actions.',
                       'Moderate recall/precision and substantial false alerts/misses remain.',
                       'Backend aggregation is not implemented; no web feature or database change.']}
    write_json(FINAL / 'evaluation.json', result)
    if digest(FINAL / 'model.joblib') != selected['artifact_sha256']:
        raise ValueError('Frozen model changed during evaluation')
    return result


def write_report(result):
    candidate = result['selection']['candidate']
    rows = result['metrics']
    primary = next(row for row in rows if row['partition'] == 'reused_2014J_benchmark'
                   and row['threshold_type'] == 'frozen_validation_F1')
    lines = ['# Final OULAD training and evaluation report', '',
        '**Status: training/evaluation completed for the defined OULAD research prototype. No integration performed.**', '',
        '## Frozen candidate', '', f'- Source run: `{candidate["run_id"]}`.',
        f'- Model: `{candidate["model"]}`; exact settings are retained in `config.json` and `selection.json`.',
        f'- CV average precision: {candidate["mean_cv_average_precision"]:.6f}; fold standard deviation: {candidate["cv_ap_std"]:.6f}.',
        '- Selected by development CV AP before benchmark evaluation; the tiny lead over leaf 40 is not a significant-superiority claim.',
        f'- Frozen validation-selected threshold: {candidate["threshold"]:.9f}.',
        '- No retraining, refitting or threshold changes during final evaluation.', '',
        '## Evaluation', '',
        f'Development: {result["development_rows"]:,}; separate threshold selection: {result["threshold_selection_rows"]:,}; reused 2014J benchmark: {result["benchmark_rows"]:,}. Student IDs are disjoint across partitions.', '',
        '| Partition | Model/threshold | Accuracy | Precision | Recall | F1 | ROC AUC | AP | False alerts | Missed outcomes |',
        '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for row in rows:
        lines.append(f'| {row["partition"]} | {row["model"]}/{row["threshold_type"]} | {row["accuracy"]:.2%} | {row["precision"]:.2%} | {row["recall"]:.2%} | {row["f1"]:.4f} | {row["roc_auc"]:.4f} | {row["average_precision"]:.4f} | {row["false_positive"]} | {row["false_negative"]} |')
    lines += ['', '**Validation is used to choose the threshold; the benchmark is reused. These are not new independent acceptance-test results.**', '',
        f'The frozen research threshold flags {primary["true_positive"]:,} actual non-success registrations, misses {primary["false_negative"]:,}, and generates {primary["false_positive"]:,} false alerts. These errors must remain visible in any prototype demo.', '',
        '## Prediction checks', '',
        f'- All {result["prediction_checks"]["benchmark_vectors_validated"]:,} benchmark feature vectors passed schema/consistency validation.',
        f'- {result["prediction_checks"]["sample_scorer_parity_rows"]} representative rows matched standalone scoring to direct pipeline output.',
        f'- All {result["prediction_checks"]["export_pipeline_parity_rows"]:,} exported predictions matched the frozen reloaded model.',
        '- No assessments due produces an explicit unscored result, not a fabricated grade.',
        '- No submissions preserves missing timing; invalid, non-finite or contradictory values are rejected.',
        '- The previous default version-2 scorer remains unchanged. Use `research_predict.py --final` to explicitly choose this final package.', '',
        '## What is complete and what remains', '',
        'The research training/tuning phase can close. The selected model, preprocessing, threshold, feature contract, source provenance and reports are frozen and technically checked. This is not a claim that a particular accuracy number makes the model universally reliable.', '',
        'The next stage is separately authorized technical integration work: map existing gradebook/assessment/submission fields into the same cutoff aggregates, handle unsupported/missing history, preserve role permissions, visibly label research outputs and test the connected workflow. That work is not performed here.', '',
        'OULAD remains the chosen public training dataset. No school-provided training dataset is required to continue this defined research prototype. No Philippine K-12 validation or school-failure probability is claimed.', '',
        '## Backend mapping review (read-only; not implemented)', '',
        '| Research input/source | Existing EduGuard fields and required handling |',
        '| --- | --- |',
        '| Observation anchor/cutoff | GradingPeriod.start_date/end_date exist but are optional. Do not guess an anchor or run before the trained day-56 cutoff. |',
        '| Assessment opportunities | GradeAssessment.assessment_date/due_date. Apply supported categories and due-by-cutoff rules; class assignments and later edits require explicit handling. |',
        '| Submitted work | GradeScore.submitted_on/recorded_at. Missing date does not prove an unsubmitted assignment; late encoding and historical reconstruction require a defined rule. |',
        '| Identity/cohort | GradeEnrollment links the permanent Student to the Gradebook. Preserve subject, section, period and student identity boundaries. |',
        '| Not model inputs | No QR attendance, official grades, student identity or demographics are used as predictors. Banked-credit behavior is dataset-specific and needs a documented school-side equivalent or inapplicability rule. |', '',
        '## Limitations', '']
    lines += ['- ' + value for value in result['limitations']]
    lines += ['', 'Source: [UCI OULAD](https://archive.ics.uci.edu/dataset/349/open+university+learning+analytics+dataset), CC BY 4.0. See source_metadata.json for attribution and downloaded-file hashes.', '',
        'No Django modules, database records, grades, login functionality, permissions or website pages were modified.']
    (FINAL / 'REPORT.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def verify_final():
    contract = json.loads((FINAL / 'contract.json').read_text(encoding='utf-8'))
    if digest(FINAL / 'model.joblib') != contract['artifact_sha256']:
        raise ValueError('Final checksum mismatch')
    source = BASE / 'runs' / contract['source_run'] / 'model.joblib'
    if digest(source) != contract['artifact_sha256']:
        raise ValueError('Final package differs from the original trained model')
    data = prepare_data(); artifact = joblib.load(FINAL / 'model.joblib')
    checks, score = prediction_checks(data, artifact)
    exported = pd.read_csv(FINAL / 'predictions.csv')
    if not np.allclose(score, exported.uncalibrated_score):
        raise ValueError('Saved final prediction scores do not reproduce')
    if not np.array_equal((score >= artifact['threshold']).astype(int), exported.predicted_non_success):
        raise ValueError('Saved final labels do not reproduce')
    return checks


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true', required=True, help='Read-only verification of the frozen final package')
    parser.parse_args()
    print(json.dumps(verify_final(), indent=2))
