"""Validated standalone OULAD prototype scoring; no Django/database access."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import sys

BASE = Path(__file__).resolve().parent
FEATURES = ['early_assessments_due', 'early_submissions_completed',
            'early_completion_rate', 'days_since_last_submission',
            'early_on_time_completion_rate', 'early_mean_submission_delay',
            'early_submission_day_span']


def number(value, name, nullable=False):
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{name} must be a number' + (' or null' if nullable else ''))
    if not math.isfinite(value):
        raise ValueError(f'{name} must be finite')
    return float(value)


def validate_payload(payload):
    if not isinstance(payload, dict) or set(payload) - {'cutoff_day', 'features', 'source_context'}:
        raise ValueError('Use cutoff_day, features and optional source_context only')
    cutoff = number(payload.get('cutoff_day'), 'cutoff_day')
    if cutoff != 56:
        raise ValueError('This prototype supports the trained day-56 cutoff only')
    values = payload.get('features')
    if not isinstance(values, dict) or set(values) != set(FEATURES):
        raise ValueError('Provide exactly the seven documented submission-only features')
    clean = {name: number(values[name], name, nullable=name not in FEATURES[:2]) for name in FEATURES}
    due, completed = clean[FEATURES[0]], clean[FEATURES[1]]
    if due < 0 or completed < 0 or not due.is_integer() or not completed.is_integer() or completed > due:
        raise ValueError('Assessment counts must be nonnegative integers; completed cannot exceed due')
    if due == 0:
        if any(clean[k] not in (None, 0) for k in ['early_completion_rate', 'early_on_time_completion_rate']):
            raise ValueError('A completion rate is undefined when no assessments are due')
        if any(clean[k] is not None for k in ['days_since_last_submission', 'early_mean_submission_delay', 'early_submission_day_span']):
            raise ValueError('No qualifying submission timing exists when no assessments are due')
        return clean, False
    rate = clean['early_completion_rate']
    on_time = clean['early_on_time_completion_rate']
    if rate is None or not 0 <= rate <= 1 or not math.isclose(rate, completed / due, rel_tol=1e-8, abs_tol=1e-8):
        raise ValueError('Completion rate must equal completed / due')
    if on_time is None or not 0 <= on_time <= 1 or on_time > rate + 1e-8:
        raise ValueError('On-time completion rate must be between zero and completion rate')
    timing = ['days_since_last_submission', 'early_mean_submission_delay', 'early_submission_day_span']
    if completed == 0:
        if any(clean[k] is not None for k in timing):
            raise ValueError('Unobserved submission timing must remain null')
    else:
        gap = clean['days_since_last_submission']
        if gap is None or gap < 0 or clean['early_mean_submission_delay'] is None:
            raise ValueError('Observed submissions require a nonnegative time gap and a delay value')
        span = clean['early_submission_day_span']
        if completed == 1 and span is not None:
            raise ValueError('A submission span requires at least two submissions; otherwise use null')
        if completed >= 2 and (span is None or span < 0):
            raise ValueError('Two or more submissions require a nonnegative span')
    return clean, True


def score_payload(payload, *, use_final=False):
    clean, supported = validate_payload(payload)
    base_output = {'research_only': True, 'training_dataset': 'OULAD',
                   'school_validated': False, 'automatic_school_action': False,
                   'cutoff_day': 56}
    if not supported:
        return {**base_output, 'status': 'not_scored_no_assessments_due',
                'research_prediction': None, 'uncalibrated_model_score': None}

    # Load only our pinned, locally produced artifact, never a user-supplied model.
    contract_file = BASE / 'final_model/contract.json' if use_final else BASE / 'model_contract.json'
    contract = json.loads(contract_file.read_text(encoding='utf-8'))
    relative = 'final_model/model.joblib' if use_final else 'output/tuning_v2/primary_submission_only.joblib'
    path = (BASE / relative).resolve()
    if contract['artifact'] != relative or not path.is_relative_to(BASE):
        raise ValueError('Unexpected research-model artifact path')
    if hashlib.sha256(path.read_bytes()).hexdigest() != contract['artifact_sha256']:
        raise ValueError('Research-model artifact checksum changed; review before scoring')
    import joblib
    import pandas as pd
    artifact = joblib.load(path)
    if artifact['features'] != FEATURES or contract['features'] != FEATURES:
        raise ValueError('Model feature order does not match the contract')
    if artifact['threshold'] != contract['threshold'] or artifact['cutoff_day'] != 56:
        raise ValueError('Model threshold/cutoff does not match the contract')
    frame = pd.DataFrame([clean], columns=FEATURES).astype(float)
    pipeline = artifact['pipeline']
    score = float(pipeline.predict_proba(frame)[0, list(pipeline.classes_).index(1)])
    if not math.isfinite(score):
        raise ValueError('Model produced a non-finite score')
    outside = [key for key, value in clean.items() if value is not None
               and not contract['reference_ranges'][key]['min'] <= value <= contract['reference_ranges'][key]['max']]
    return {**base_output,
            'status': 'scored_outside_reference_range' if outside else 'scored',
            'model_version': contract['model_version'],
            'research_prediction': 'non_success' if score >= artifact['threshold'] else 'success',
            'uncalibrated_model_score': score, 'research_threshold': artifact['threshold'],
            'reference_range_warnings': outside,
            'label_definition': 'non_success = OULAD Fail/Withdrawn; success = Pass/Distinction',
            'interpretation': 'Research output only; this score is not a calibrated school-failure probability.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='JSON feature payload; see examples/oulad_input.json')
    parser.add_argument('--final', action='store_true', help='Use the separately frozen final research model')
    args = parser.parse_args()
    try:
        def reject_constant(value):
            raise ValueError(f'Non-finite JSON value: {value}')
        payload = json.loads(args.input.read_text(encoding='utf-8-sig'), parse_constant=reject_constant)
        print(json.dumps(score_payload(payload, use_final=args.final), indent=2, allow_nan=False))
    except (ValueError, KeyError, OSError) as exc:
        print(f'Input/model error: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
