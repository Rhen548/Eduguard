"""Read-only pinned research inference. No Django, secrets, training or writes."""
import sys,json,hashlib,math
from pathlib import Path
ROOT=Path(__file__).resolve().parent/'attendance_grade_research'/'runs'/'20261117_103700_0a9bb11a'
MODEL_SHA='c865b33402be30f3f0a59cce65eff95c6bd13627f84bc0976cbbd00fb5877cad'
CONTRACT_SHA='1c9346c6282d705d82e9d415dd0ebdfcf2cb3895924084481e3ca787d7546428'


def main():
    raw=sys.stdin.read(65537)
    if len(raw)>65536:raise ValueError('Input too large.')
    data=json.loads(raw)
    if set(data)!={'features'}:raise ValueError('Only numeric features are accepted.')
    spec_raw=(ROOT/'contract.json').read_bytes()
    if hashlib.sha256(spec_raw).hexdigest()!=CONTRACT_SHA or hashlib.sha256((ROOT/'model.joblib').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('Package changed.')
    spec=json.loads(spec_raw);features=data['features']
    if set(features)!=set(spec['features']):raise ValueError('Wrong features.')
    for key,value in features.items():
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not spec['ranges'][key]['min']<=value<=spec['ranges'][key]['max']:raise ValueError('Invalid feature.')
    if int(features['absence_count'])!=features['absence_count']:raise ValueError('Invalid absence count.')
    import joblib
    model=joblib.load(ROOT/'model.joblib')
    score=float(model.predict_proba([[features[key] for key in spec['features']]])[0,1])
    print(json.dumps({'status':'scored','training_dataset':'UCI Student Performance','model_version':spec['model_version'],
        'uncalibrated_model_score':score,'research_threshold':spec['threshold'],
        'research_prediction':'non_success' if score>=spec['threshold'] else 'success',
        'research_only':True,'school_validated':False,'automatic_school_action':False,
        'target':spec['target'],'attendance_cutoff_verified':False,'reference_range_warnings':[]}))


if __name__=='__main__':
    try:main()
    except Exception:
        print(json.dumps({'status':'model_unavailable','research_only':True}));sys.exit(2)
