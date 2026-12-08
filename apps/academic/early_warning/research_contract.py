"""Pinned, explicitly approved research scope. Never an ordinary school predictor."""
import hashlib,json,math
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError

RUN='20261117_103700_0a9bb11a'
MODEL_SHA='c865b33402be30f3f0a59cce65eff95c6bd13627f84bc0976cbbd00fb5877cad'
CONTRACT_SHA='1c9346c6282d705d82e9d415dd0ebdfcf2cb3895924084481e3ca787d7546428'
RESULTS_SHA='4eca55f817e75255dd72dab90b695421fefdbe646b92ea44cf5d35993dac51b7'
PREFIX='uci-attendance-grade-v1:'
FEATURES=('absence_count','previous_grade_percent','current_grade_percent')


def folder():return Path(settings.BASE_DIR)/'ml_training'/'attendance_grade_research'/'runs'/RUN


def contract():
    try:
        root=folder();raw=(root/'contract.json').read_bytes()
        if hashlib.sha256(raw).hexdigest()!=CONTRACT_SHA or hashlib.sha256((root/'model.joblib').read_bytes()).hexdigest()!=MODEL_SHA:
            raise ValueError('The research package differs from the reviewed model.')
        value=json.loads(raw)
        if tuple(value['features'])!=FEATURES or value['model_sha256']!=MODEL_SHA or value['allowed_context']!='DEMO_REPLAY':raise ValueError('Unknown research contract.')
        return value
    except (OSError,KeyError,TypeError) as error:raise ValueError('The attendance-and-grades research package is unavailable.') from error


def evaluation():
    raw=(folder()/'results.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=RESULTS_SHA:raise ValueError('The saved research evaluation changed.')
    data=json.loads(raw)
    values=data['held_out_test'];baseline=data['held_out_dummy']
    return {'accuracy':round(values['accuracy']*100,2),'precision':round(values['precision']*100,2),
        'recall':round(values['recall']*100,2),'balanced_accuracy':round(values['balanced_accuracy']*100,2),
        'baseline_accuracy':round(baseline['accuracy']*100,2),'false_alerts':values['false_alerts'],
        'missed_outcomes':values['missed_outcomes'],'test_rows':data['split_rows']['test'],'run_id':RUN}


def validate_features(features):
    if not isinstance(features,dict) or set(features)!=set(FEATURES):raise ValueError('Use exactly the verified attendance and two grade-percentage inputs.')
    spec=contract()
    for key,value in features.items():
        if isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value):raise ValueError('A research input is missing or invalid.')
        limits=spec['ranges'][key]
        if not limits['min']<=value<=limits['max']:raise ValueError(key+' is outside the observed source-data range.')
    if int(features['absence_count'])!=features['absence_count']:raise ValueError('Absence count must be a whole number.')


def mapping(features):
    from .integrity import digest
    return PREFIX+digest(features)[:24]


def validate_snapshot(snapshot):
    from django.utils import timezone
    from ..models import EarlyWarningDemoScenario
    from .research_services import registration
    source=snapshot.source_state;source.verify_integrity()
    if timezone.is_naive(snapshot.created_at) or snapshot.created_at<source.observed_at:
        raise ValidationError('Research evidence must be recorded before its input snapshot; recording time cannot be backdated.')
    if snapshot.evaluation_context!='DEMO_REPLAY' or not registration(source.gradebook):
        raise ValidationError('This model is restricted to registered research presentation records.')
    if snapshot.enrollment.gradebook_id!=source.gradebook_id or snapshot.cutoff_date!=source.gradebook.period.end_date:
        raise ValidationError('Research input and class/cutoff do not match.')
    if (snapshot.model_sha256,snapshot.contract_sha256)!=(MODEL_SHA,CONTRACT_SHA):raise ValidationError('Unknown research model package.')
    if snapshot.mapping_version!=mapping(snapshot.features):raise ValidationError('Research input fingerprint differs from its mapping.')
    if source.payload.get('schema')!='attendance-grade-research-v1':raise ValidationError('Unknown research evidence schema.')
    members=source.payload.get('inputs',{})
    if members.get(str(snapshot.enrollment_id))!=snapshot.features:raise ValidationError('Research features differ from their recorded academic/attendance evidence.')
    if not any(member['id']==snapshot.enrollment_id and member['student_id']==snapshot.enrollment.student_id for member in source.payload.get('enrollments',[])):
        raise ValidationError('The permanent student identity is not in this research roster.')
    try:validate_features(snapshot.features)
    except ValueError as error:raise ValidationError(str(error)) from error


def validate_output(output):
    spec=contract()
    if not isinstance(output,dict) or output.get('status')!='scored' or output.get('training_dataset')!='UCI Student Performance':raise ValueError('Unknown research model output.')
    score=output.get('uncalibrated_model_score')
    if isinstance(score,bool) or not isinstance(score,(int,float)) or not math.isfinite(score) or not 0<=score<=1:raise ValueError('Invalid research score.')
    if output.get('research_threshold')!=spec['threshold'] or output.get('model_version')!=spec['model_version']:raise ValueError('Research model version or threshold changed.')
    if output.get('research_prediction')!=('non_success' if score>=spec['threshold'] else 'success'):raise ValueError('Research class and threshold disagree.')
    if output.get('research_only') is not True or output.get('school_validated') is not False or output.get('automatic_school_action') is not False:raise ValueError('This result must retain its research interpretation.')
    return output
