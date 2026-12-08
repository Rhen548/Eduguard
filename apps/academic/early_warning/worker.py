"""Isolated trusted-model boundary: no school identities or app secrets sent."""
import json
import math
import os
from pathlib import Path
import subprocess
from django.conf import settings
from .contract import CUTOFF_DAY,MODEL_SHA256,load_contract,validate_features,outside_reference


def validate_output(output,contract):
    if not isinstance(output,dict) or output.get('status')!='scored':raise ValueError('The isolated worker did not confirm a scored research output.')
    if output.get('training_dataset')!='OULAD':raise ValueError('Worker output has an unexpected training source.')
    if output.get('research_only') is not True or output.get('school_validated') is not False or output.get('automatic_school_action') is not False:
        raise ValueError('Worker output has an unsupported interpretation.')
    score=output.get('uncalibrated_model_score');threshold=output.get('research_threshold')
    if isinstance(score,bool) or not isinstance(score,(float,int)) or not math.isfinite(score) or not 0<=score<=1:raise ValueError('Worker returned an invalid model score.')
    if isinstance(threshold,bool) or threshold!=contract['threshold'] or output.get('cutoff_day')!=CUTOFF_DAY or output.get('model_version')!=contract['model_version']:
        raise ValueError('Worker output does not match the frozen contract.')
    expected='non_success' if score>=threshold else 'success'
    if output.get('research_prediction')!=expected or output.get('reference_range_warnings')!=[]:raise ValueError('Worker class/reference checks failed.')
    return output


def score_features(features):
    contract=load_contract();validate_features(features)
    if not features['early_assessments_due'] or outside_reference(features,contract):raise ValueError('No model call for no-due or outside-reference inputs.')
    root=(Path(settings.BASE_DIR)/'ml_training').resolve()
    python=root/('.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python')
    script=root/'model_worker.py'
    if not python.is_file() or not script.is_file():raise ValueError('The isolated ML environment/worker is unavailable.')
    payload={'cutoff_day':CUTOFF_DAY,'features':features}
    environment={key:value for key,value in os.environ.items() if key.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','USERPROFILE','HOMEDRIVE','HOMEPATH'}}
    environment.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    try:
        result=subprocess.run([str(python),'-I','-B',str(script)],input=json.dumps(payload,allow_nan=False),text=True,capture_output=True,
                              cwd=root,env=environment,timeout=30,**({'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}))
    except subprocess.TimeoutExpired as error:raise ValueError('Model worker timed out. No school record or frozen input was changed.') from error
    except OSError as error:raise ValueError('The isolated model worker could not start.') from error
    if result.returncode:raise ValueError('Model package could not produce a verified output. Inspect the isolated ML environment; school data was retained.')
    if len(result.stdout)>65536:raise ValueError('Unexpectedly large model response.')
    try:output=json.loads(result.stdout,parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Non-finite model response.')))
    except (ValueError,TypeError) as error:raise ValueError('Model worker returned invalid JSON.') from error
    return validate_output(output,contract)
