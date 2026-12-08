"""Repeatable research sessions; writes only to a new ml_training/runs directory."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json
import uuid

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, average_precision_score, balanced_accuracy_score,
                            confusion_matrix, f1_score, precision_recall_curve,
                            precision_score, recall_score, roc_auc_score)
from sklearn.model_selection import GroupShuffleSplit, StratifiedGroupKFold, cross_validate
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from oulad_tuning_features import EXTENDED_PRIMARY, EXTENDED_SCORE, build_extended_features

BASE = Path(__file__).resolve().parent
RUNS = BASE / 'runs'


def now():
    return datetime.now(ZoneInfo('Asia/Manila')).isoformat()


def default_config():
    return {'model': 'compare', 'features': 'submission-only', 'trees': 150,
            'max_iter': 150, 'learning_rate': 0.05, 'max_leaf_nodes': 7,
            'max_depth': 6, 'min_samples_leaf': 40, 'evaluate_benchmark': True}


def validate_config(config):
    defaults = default_config()
    if not isinstance(config, dict) or set(config) != set(defaults):
        raise ValueError('Use exactly the documented configuration keys')
    if config['model'] not in ['compare', 'histgb', 'random-forest', 'logistic']:
        raise ValueError('Unknown model selection')
    if config['features'] not in ['submission-only', 'score-assisted']:
        raise ValueError('Unknown feature set')
    for name, lo, hi in [('trees', 20, 1000), ('max_iter', 20, 1000),
                         ('max_leaf_nodes', 2, 63), ('max_depth', 1, 30),
                         ('min_samples_leaf', 5, 200)]:
        value = config[name]
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f'{name} must be an integer between {lo} and {hi}')
    rate = config['learning_rate']
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 < rate <= 1:
        raise ValueError('learning_rate must be greater than 0 and at most 1')
    if type(config['evaluate_benchmark']) is not bool:
        raise ValueError('evaluate_benchmark must be true or false')
    return dict(config)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def new_run(config):
    config = validate_config(config)
    run_id = datetime.now(ZoneInfo('Asia/Manila')).strftime('%Y%m%d_%H%M%S_%f') + '_' + uuid.uuid4().hex[:6]
    path = RUNS / run_id
    path.mkdir(parents=True, exist_ok=False)
    write_json(path / 'config.json', config)
    write_json(path / 'status.json', {'status': 'running', 'run_id': run_id, 'started_at_pht': now()})
    return path


def checked_run(path):
    path = Path(path).resolve()
    if path.parent != RUNS.resolve() or not path.is_dir():
        raise ValueError('Run directory must be directly inside ml_training/runs')
    return path


def prepare_data():
    folder = BASE / 'data/oulad'
    source = json.loads((folder / 'source_metadata.json').read_text(encoding='utf-8'))
    for name, expected in source['file_sha256'].items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Dataset fingerprint changed: {name}')
    frames = [pd.read_csv(folder / name, na_values=['?']) for name in
              ['studentInfo.csv', 'studentRegistration.csv', 'assessments.csv', 'studentAssessment.csv']]
    table, audit = build_extended_features(*frames, cutoff=56)
    historical = table.loc[table.code_presentation.str.startswith('2013')].reset_index(drop=True)
    dev_i, val_i = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=42).split(
        historical, groups=historical.id_student))
    dev, val = historical.iloc[dev_i].copy(), historical.iloc[val_i].copy()
    benchmark = table.loc[table.code_presentation.eq('2014J') & ~table.id_student.isin(historical.id_student)].copy()
    if not set(dev.id_student).isdisjoint(set(val.id_student)):
        raise ValueError('Development/validation student overlap')
    if not set(historical.id_student).isdisjoint(set(benchmark.id_student)):
        raise ValueError('Historical/benchmark student overlap')
    return {'dev': dev, 'validation': val, 'benchmark': benchmark, 'source': source, 'audit': audit}


def _pipeline(estimator, scale=False):
    steps = [('impute', SimpleImputer(strategy='median', add_indicator=True))]
    if scale:
        steps.append(('scale', StandardScaler()))
    return Pipeline(steps + [('model', estimator)])


def fit_session(data, config, run_path):
    config = validate_config(config)
    path = checked_run(run_path)
    dev, val = data['dev'], data['validation']
    features = EXTENDED_PRIMARY if config['features'] == 'submission-only' else EXTENDED_SCORE
    candidates = {
        'logistic': _pipeline(LogisticRegression(class_weight='balanced', max_iter=2000, random_state=42), True),
        'random-forest': _pipeline(RandomForestClassifier(n_estimators=config['trees'],
            max_depth=config['max_depth'], min_samples_leaf=config['min_samples_leaf'],
            class_weight='balanced_subsample', n_jobs=1, random_state=42)),
        'histgb': _pipeline(HistGradientBoostingClassifier(max_iter=config['max_iter'],
            learning_rate=config['learning_rate'], max_leaf_nodes=config['max_leaf_nodes'],
            min_samples_leaf=config['min_samples_leaf'], class_weight='balanced',
            l2_regularization=1., early_stopping=False, random_state=42)),
    }
    if config['model'] != 'compare':
        candidates = {config['model']: candidates[config['model']]}
    y = dev.academic_non_success.to_numpy()
    folds = list(StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=42).split(
        dev[features], y, dev.id_student))
    for train_i, validation_i in folds:
        if not set(dev.iloc[train_i].id_student).isdisjoint(set(dev.iloc[validation_i].id_student)):
            raise ValueError('Cross-validation student overlap')
    cv_rows = []
    for name, model in candidates.items():
        print(f'Training grouped CV: {name}', flush=True)
        scores = cross_validate(model, dev[features], y, cv=folds, n_jobs=1,
            scoring={'ap': 'average_precision', 'accuracy': 'accuracy', 'roc_auc': 'roc_auc'}, error_score='raise')
        cv_rows.append({'model': name, 'cv_average_precision': float(scores['test_ap'].mean()),
            'cv_ap_std': float(scores['test_ap'].std()), 'cv_accuracy': float(scores['test_accuracy'].mean()),
            'cv_roc_auc': float(scores['test_roc_auc'].mean())})
    selected = max(cv_rows, key=lambda row: row['cv_average_precision'])['model']
    model = clone(candidates[selected]).fit(dev[features], y)
    val_score = model.predict_proba(val[features])[:, list(model.classes_).index(1)]
    y_val = val.academic_non_success.to_numpy()
    precision, recall, thresholds = precision_recall_curve(y_val, val_score)
    denominator = precision[:-1] + recall[:-1]
    f1 = np.divide(2 * precision[:-1] * recall[:-1], denominator,
                   out=np.zeros_like(thresholds), where=denominator > 0)
    tied = np.flatnonzero(np.isclose(f1, f1.max(), atol=1e-12, rtol=0))
    index = max(tied, key=lambda i: (precision[i], thresholds[i]))
    threshold = float(thresholds[index])
    cv_table = pd.DataFrame(cv_rows)
    cv_table.to_csv(path / 'cross_validation.csv', index=False)
    baseline = _pipeline(DummyClassifier(strategy='prior')).fit(dev[features], y)
    artifact = {'pipeline': model, 'features': features, 'threshold': threshold, 'cutoff_day': 56,
                'selected_model': selected, 'config': config, 'research_only': True,
                'approved_for_integration': False, 'source': data['source']}
    import joblib
    joblib.dump(artifact, path / 'model.joblib')
    frozen_hash = hashlib.sha256((path / 'model.joblib').read_bytes()).hexdigest()
    write_json(path / 'selection.json', {'selected_model': selected, 'threshold': threshold,
        'selection_metric': 'development grouped CV average precision',
        'threshold_metric': 'separate 2013 validation F1', 'model_sha256': frozen_hash,
        'frozen_before_benchmark': True})
    return {'model': model, 'baseline': baseline, 'features': features, 'threshold': threshold,
            'selected_model': selected, 'cv_table': cv_table, 'frozen_hash': frozen_hash}


def metrics(y, prediction, scores):
    matrix = confusion_matrix(y, prediction, labels=[0, 1])
    return {'accuracy': float(accuracy_score(y, prediction)),
        'balanced_accuracy': float(balanced_accuracy_score(y, prediction)),
        'precision': float(precision_score(y, prediction, zero_division=0)),
        'recall': float(recall_score(y, prediction, zero_division=0)),
        'f1': float(f1_score(y, prediction, zero_division=0)),
        'roc_auc': float(roc_auc_score(y, scores)),
        'average_precision': float(average_precision_score(y, scores)),
        'alert_rate': float(np.mean(prediction)), 'true_positive': int(matrix[1, 1]),
        'false_positive': int(matrix[0, 1]), 'false_negative': int(matrix[1, 0]),
        'true_negative': int(matrix[0, 0]), 'confusion_matrix': matrix.tolist()}


def evaluate_session(data, fit, config, run_path):
    path = checked_run(run_path)
    rows, predicted, chart_data = [], [], {}
    partitions = [('validation_threshold_selection', data['validation'])]
    if config['evaluate_benchmark']:
        partitions.append(('reused_2014J_benchmark', data['benchmark']))
    for label, frame in partitions:
        y = frame.academic_non_success.to_numpy()
        scores = fit['model'].predict_proba(frame[fit['features']])[:, list(fit['model'].classes_).index(1)]
        for name, threshold in [('default_0.5', .5), ('validation_F1', fit['threshold'])]:
            rows.append({'partition': label, 'model': fit['selected_model'], 'threshold_type': name,
                         'threshold': threshold, **metrics(y, (scores >= threshold).astype(int), scores)})
        baseline_score = fit['baseline'].predict_proba(frame[fit['features']])[:, list(fit['baseline'].classes_).index(1)]
        rows.append({'partition': label, 'model': 'Dummy baseline', 'threshold_type': 'baseline_0.5',
                     'threshold': .5, **metrics(y, (baseline_score >= .5).astype(int), baseline_score)})
        export = frame[['code_module', 'code_presentation', 'id_student', 'final_result']].copy()
        export['partition'] = label
        export['predicted_non_success'] = (scores >= fit['threshold']).astype(int)
        export['uncalibrated_score'] = scores
        predicted.append(export)
        chart_data[label] = {'y': y, 'scores': scores, 'prediction': (scores >= fit['threshold']).astype(int)}
    pd.DataFrame([{key: value for key, value in row.items() if key != 'confusion_matrix'}
                  for row in rows]).to_csv(path / 'metrics.csv', index=False)
    pd.concat(predicted).to_csv(path / 'predictions.csv', index=False)
    if hashlib.sha256((path / 'model.joblib').read_bytes()).hexdigest() != fit['frozen_hash']:
        raise ValueError('Frozen model file changed during evaluation')
    return rows, chart_data


def finish_session(data, fit, config, run_path, rows):
    import importlib.metadata
    import platform
    path = checked_run(run_path)
    result = {'run_id': path.name, 'finished_at_pht': now(), 'status': 'completed', 'config': config,
        'source': data['source'], 'features': fit['features'], 'selected_model': fit['selected_model'],
        'threshold': fit['threshold'], 'model_sha256': fit['frozen_hash'],
        'development_rows': len(data['dev']), 'threshold_selection_rows': len(data['validation']),
        'benchmark_rows': len(data['benchmark']) if config['evaluate_benchmark'] else None,
        'protocol': 'Fixed seed 42; 2013 grouped 75/25 development/threshold selection; development-only 3-fold grouped CV; frozen pipeline; optional reused unseen-student 2014J benchmark.',
        'metric_notes': ['Validation metrics were used for threshold selection; they are not an unbiased final estimate.',
                         '2014J is a previously inspected benchmark, not a fresh acceptance test.',
                         'Model selection uses development CV AP, never benchmark accuracy.',
                         'Identical data/settings are expected to reproduce identical metrics.',
                         'OULAD university research outcomes are not DepEd grades.',
                         'Score-assisted mode assumes scores were available by cutoff; publication timestamps are absent.'],
        'approved_for_integration': False, 'research_only': True, 'metrics': rows,
        'environment': {name: importlib.metadata.version(name) for name in
                        ['scikit-learn', 'numpy', 'pandas', 'ipykernel', 'nbclient']},
        'python': platform.python_version(),
        'code_sha256': {name: hashlib.sha256((BASE / name).read_bytes()).hexdigest() for name in
                        ['training_session.py', 'oulad_features.py', 'oulad_tuning_features.py']}}
    write_json(path / 'results.json', result)
    lines = ['# OULAD training run ' + path.name, '', 'Model: ' + fit['selected_model'],
             'Features: ' + config['features'], f'Research threshold: {fit["threshold"]:.6f}', '',
             '| Partition | Threshold | Accuracy | Precision | Recall | F1 | False alerts | Missed outcomes |',
             '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for row in rows:
        lines.append(f'| {row["partition"]} | {row["threshold_type"]} | {row["accuracy"]:.2%} | {row["precision"]:.2%} | {row["recall"]:.2%} | {row["f1"]:.4f} | {row["false_positive"]} | {row["false_negative"]} |')
    lines += ['', 'Validation was used for threshold choice; the benchmark is reused.',
              'No automatic promotion, integration, school decision or database changes.',
              'Same settings/data usually reproduce the same result. More runs do not guarantee improvement.']
    (path / 'REPORT.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    write_json(path / 'status.json', {'status': 'completed', 'run_id': path.name, 'finished_at_pht': result['finished_at_pht']})
    return result
