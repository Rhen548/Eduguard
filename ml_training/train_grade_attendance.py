"""Validate/train the approved target in the separate ML environment; no deployment."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4
from grade_attendance.data_contract import FEATURES,TARGET,load_dataset


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',required=True,type=Path)
    parser.add_argument('--manifest',required=True,type=Path)
    parser.add_argument('--validate-only',action='store_true')
    args=parser.parse_args()
    try:rows,manifest,dataset_hash=load_dataset(args.data,args.manifest)
    except (ValueError,OSError) as error:parser.exit(2,'Data not ready: '+str(error)+'\nNo model was trained or deployed.\n')
    summary={'target':TARGET,'rows':len(rows),'students':len({r['student_key'] for r in rows}),
        'below_75':sum(r['label'] for r in rows),'features':list(FEATURES),'dataset_sha256':dataset_hash,
        'integration_performed':False}
    print(json.dumps(summary,indent=2))
    if args.validate_only:return
    if len(rows)<80 or len({r['student_key'] for r in rows})<40 or min(summary['below_75'],len(rows)-summary['below_75'])<15:
        parser.exit(2,'Not enough independent students and both outcomes for train/validation/test evaluation. No training performed.\n')
    import joblib
    import numpy as np
    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.model_selection import GroupShuffleSplit,StratifiedGroupKFold,cross_val_score
    from sklearn.metrics import accuracy_score,balanced_accuracy_score,precision_score,recall_score,f1_score,roc_auc_score,average_precision_score,confusion_matrix
    x=np.array([[r['features'][key] for key in FEATURES] for r in rows],dtype=float)
    y=np.array([r['label'] for r in rows]);groups=np.array([r['student_key'] for r in rows])
    development,test=next(GroupShuffleSplit(n_splits=1,test_size=.2,random_state=42).split(x,y,groups))
    inner_train,inner_validation=next(GroupShuffleSplit(n_splits=1,test_size=.25,random_state=43).split(x[development],y[development],groups[development]))
    train,validation=development[inner_train],development[inner_validation]
    for name,indices in [('train',train),('validation',validation),('test',test)]:
        if len(set(y[indices]))!=2:parser.exit(2,f'{name} does not contain both outcomes. Obtain more independent records; do not tune seeds against test results.\n')
    assert not (set(groups[train])&set(groups[validation]) or set(groups[train])&set(groups[test]) or set(groups[validation])&set(groups[test]))
    for label in [0,1]:
        if len(set(groups[train][y[train]==label]))<5:parser.exit(2,'Insufficient training student groups per outcome for five-fold evaluation.\n')
    cv=StratifiedGroupKFold(n_splits=5,shuffle=True,random_state=44)
    candidates={'logistic':make_pipeline(StandardScaler(),LogisticRegression(max_iter=1000,random_state=42)),
                'histgb':HistGradientBoostingClassifier(max_iter=150,min_samples_leaf=20,random_state=42)}
    cv_scores={name:cross_val_score(model,x[train],y[train],groups=groups[train],cv=cv,scoring='average_precision').tolist() for name,model in candidates.items()}
    if not all(np.isfinite(values).all() for values in cv_scores.values()):parser.exit(2,'Cross-validation was not valid; review the independent groups before continuing.\n')
    selected=max(candidates,key=lambda name:float(np.mean(cv_scores[name])))
    model=candidates[selected];model.fit(x[train],y[train])
    validation_probability=model.predict_proba(x[validation])[:,1]
    thresholds=np.linspace(.1,.9,81)
    threshold=float(max(thresholds,key=lambda value:(f1_score(y[validation],validation_probability>=value),-abs(value-.5))))
    baseline=DummyClassifier(strategy='prior').fit(x[train],y[train])
    def metrics(indices,predictor,cut):
        probability=predictor.predict_proba(x[indices])[:,1];prediction=probability>=cut;actual=y[indices]
        tn,fp,fn,tp=confusion_matrix(actual,prediction,labels=[0,1]).ravel()
        return {'accuracy':float(accuracy_score(actual,prediction)), 'balanced_accuracy':float(balanced_accuracy_score(actual,prediction)),
            'precision':float(precision_score(actual,prediction,zero_division=0)),'recall':float(recall_score(actual,prediction,zero_division=0)),
            'f1':float(f1_score(actual,prediction,zero_division=0)),'roc_auc':float(roc_auc_score(actual,probability)),
            'average_precision':float(average_precision_score(actual,probability)),'true_positive':int(tp),'true_negative':int(tn),
            'false_alerts':int(fp),'missed_outcomes':int(fn)}
    root=Path(__file__).resolve().parent
    run_id=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]
    output=root/'grade_attendance'/'runs'/run_id;output.mkdir(parents=True,exist_ok=False)
    joblib.dump(model,output/'model.joblib')
    report={**summary,'run_id':run_id,'model':selected,'threshold':threshold,'cv_average_precision':cv_scores,
        'partitions':{name:{'rows':len(indices),'students':len(set(groups[indices]))} for name,indices in [('train',train),('validation',validation),('test',test)]},
        'validation_used_for_threshold':metrics(validation,model,threshold),'held_out_test':metrics(test,model,threshold),
        'held_out_dummy':metrics(test,baseline,.5),'model_sha256':hashlib.sha256((output/'model.joblib').read_bytes()).hexdigest(),
        'scope':'Source-dataset research evaluation; not automatically validated for EduGuard students.',
        'school_validated':False,'integration_approved':False,'test_reuse_warning':'This holdout is used by this run. Repeated tuning against it is not independent testing.'}
    (output/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    (output/'source_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    lines=['# Attendance and grades — research evaluation','',f'Run: {run_id}',f'Target: {TARGET}',f'Model: {selected}',f'Threshold: {threshold:.4f}',
        '', '## Held-out results','', '| Metric | Model | Dummy baseline |','| --- | ---: | ---: |']
    for key in ['accuracy','balanced_accuracy','precision','recall','f1','roc_auc','average_precision','false_alerts','missed_outcomes']:
        lines.append(f'| {key} | {report["held_out_test"][key]:.4f} | {report["held_out_dummy"][key]:.4f} |')
    lines+=['','Student groups do not overlap across partitions. Preprocessing and candidate selection use training folds; threshold selection uses validation only.',
        'This report does not approve school integration or establish school accuracy. No Django database, SMS, old model or deployment setting was changed.']
    (output/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('TRAINING COMPLETED — '+run_id)
    print('Held-out accuracy: '+format(report['held_out_test']['accuracy'],'.2%'))
    print('Held-out recall: '+format(report['held_out_test']['recall'],'.2%'))
    print('Report: '+str(output/'REPORT.md'))
    print('No integration or old-model replacement performed.')


if __name__=='__main__':main()
