"""Pinned model contract and pure validation; no ML libraries in Django."""
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
import hashlib
import json
import math
from pathlib import Path
from django.conf import settings

CUTOFF_DAY=56
MAPPING_VERSION='oulad-submission-period-v1'
MODEL_SHA256='42b9ed01a1318b172fafeaac5755955a4a30af87fcb15516897beb7caeea608c'
CONTRACT_SHA256='c523929b1d7a3dad6bb6ecfa3f2b6cf865b198bd1a80f94a0789200386928bf4'
FEATURE_NAMES=('early_assessments_due','early_submissions_completed','early_completion_rate','days_since_last_submission','early_on_time_completion_rate','early_mean_submission_delay','early_submission_day_span')
PHT=ZoneInfo('Asia/Manila')


def cutoff_boundary(day):
    return datetime.combine(day,time.max,tzinfo=PHT).astimezone(timezone.utc)


def load_contract(check_artifact=True):
    try:return _load_contract(check_artifact)
    except OSError as error:raise ValueError('The frozen model package could not be read; existing records were retained.') from error


def _load_contract(check_artifact=True):
    root=Path(settings.BASE_DIR)/'ml_training'
    contract_path=root/'final_model/contract.json'
    if not contract_path.is_file():raise ValueError('Frozen model contract is missing.')
    data=contract_path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=CONTRACT_SHA256:raise ValueError('Frozen contract changed; an explicit model-package review is required.')
    contract=json.loads(data)
    if contract.get('features')!=list(FEATURE_NAMES) or contract.get('cutoff_day')!=CUTOFF_DAY or contract.get('artifact')!='final_model/model.joblib' or contract.get('artifact_sha256')!=MODEL_SHA256:
        raise ValueError('Model package does not match the approved seven-feature day-56 contract.')
    if check_artifact:
        artifact=root/'final_model/model.joblib'
        if not artifact.is_file():raise ValueError('Frozen trained model file is missing.')
        if hashlib.sha256(artifact.read_bytes()).hexdigest()!=MODEL_SHA256:raise ValueError('Trained model checksum changed; prediction is unavailable.')
    return contract


def validate_features(features):
    if not isinstance(features,dict) or set(features)!=set(FEATURE_NAMES):raise ValueError('Use exactly the seven submission-only features.')
    for name,value in features.items():
        if value is None and name in FEATURE_NAMES[2:]:continue
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError('Invalid numeric feature: '+name)
    due,completed=features[FEATURE_NAMES[0]],features[FEATURE_NAMES[1]]
    if due<0 or completed<0 or int(due)!=due or int(completed)!=completed or completed>due:raise ValueError('Invalid due/completed assessment counts.')
    rate,on_time=features['early_completion_rate'],features['early_on_time_completion_rate']
    timing=[features[key] for key in FEATURE_NAMES[3:] if key!='early_on_time_completion_rate']
    if due==0:
        if completed or rate is not None or on_time is not None or any(value is not None for value in timing):raise ValueError('No-due input must have undefined rates and submission timing.')
        return
    if rate is None or not math.isclose(rate,completed/due,rel_tol=1e-8,abs_tol=1e-8) or on_time is None or not 0<=on_time<=rate<=1:
        raise ValueError('Completion/on-time rates do not match the assessment counts.')
    if completed==0:
        if any(value is not None for value in timing):raise ValueError('Unobserved submission timing must remain null.')
    else:
        gap,delay,span=features['days_since_last_submission'],features['early_mean_submission_delay'],features['early_submission_day_span']
        if gap is None or gap<0 or delay is None:raise ValueError('Observed submissions require actual timing.')
        if (completed==1 and span is not None) or (completed>=2 and (span is None or span<0)):raise ValueError('Invalid submission span.')


def outside_reference(features,contract):
    return [{'feature':name,'value':value,'minimum':contract['reference_ranges'][name]['min'],'maximum':contract['reference_ranges'][name]['max']}
            for name,value in features.items() if value is not None and not contract['reference_ranges'][name]['min']<=value<=contract['reference_ranges'][name]['max']]
