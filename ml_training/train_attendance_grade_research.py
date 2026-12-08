"""Authorized UCI attendance/grade research demonstration, not school validation."""
import argparse,hashlib,io,json,zipfile
from pathlib import Path
from datetime import datetime,timezone
from uuid import uuid4

FEATURES=['absence_count','previous_grade_percent','current_grade_percent']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    args=parser.parse_args()
    import numpy as np,pandas as pd,joblib
    from sklearn.model_selection import train_test_split,StratifiedKFold,cross_val_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.dummy import DummyClassifier
    from sklearn.metrics import accuracy_score,balanced_accuracy_score,precision_score,recall_score,f1_score,roc_auc_score,average_precision_score,confusion_matrix
    root=Path(__file__).resolve().parent/'attendance_grade_research'
    raw=args.archive.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as outer:
        if 'student.zip' in outer.namelist():raw=outer.read('student.zip')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        csv=archive.read('student-por.csv');description=archive.read('student.txt')
    frame=pd.read_csv(io.BytesIO(csv),sep=';')
    assert len(frame)==649 and not frame[['G1','G2','G3','absences']].isna().any().any()
    assert frame[['G1','G2','G3']].ge(0).all().all() and frame[['G1','G2','G3']].le(20).all().all()
    assert frame['absences'].between(0,93).all()
    x=frame[['absences','G1','G2']].to_numpy(dtype=float);x[:,1:]*=5
    y=(frame['G3'].to_numpy()*5<75).astype(int)
    indices=np.arange(len(frame))
    development,test=train_test_split(indices,test_size=.2,stratify=y,random_state=42)
    train,validation=train_test_split(development,test_size=.25,stratify=y[development],random_state=43)
    cv=StratifiedKFold(n_splits=5,shuffle=True,random_state=44)
    candidates={'logistic':make_pipeline(StandardScaler(),LogisticRegression(max_iter=2000,random_state=42)),
        'random_forest':RandomForestClassifier(n_estimators=200,max_depth=6,min_samples_leaf=6,random_state=42,n_jobs=1)}
    cv_results={name:cross_val_score(model,x[train],y[train],cv=cv,scoring='average_precision').tolist() for name,model in candidates.items()}
    selected=max(candidates,key=lambda name:float(np.mean(cv_results[name])))
    model=candidates[selected].fit(x[train],y[train])
    val=model.predict_proba(x[validation])[:,1]
    threshold=float(max(np.linspace(.1,.9,81),key=lambda t:(f1_score(y[validation],val>=t),-abs(t-.5))))
    baseline=DummyClassifier(strategy='prior').fit(x[train],y[train])
    def evaluate(predictor,rows,cut):
        probability=predictor.predict_proba(x[rows])[:,1];predicted=probability>=cut
        tn,fp,fn,tp=confusion_matrix(y[rows],predicted,labels=[0,1]).ravel()
        return {'accuracy':float(accuracy_score(y[rows],predicted)),'balanced_accuracy':float(balanced_accuracy_score(y[rows],predicted)),
            'precision':float(precision_score(y[rows],predicted,zero_division=0)),'recall':float(recall_score(y[rows],predicted,zero_division=0)),
            'f1':float(f1_score(y[rows],predicted,zero_division=0)),'roc_auc':float(roc_auc_score(y[rows],probability)),
            'average_precision':float(average_precision_score(y[rows],probability)),
            'false_alerts':int(fp),'missed_outcomes':int(fn),'true_positive':int(tp),'true_negative':int(tn)}
    run_id=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]
    output=root/'runs'/run_id;output.mkdir(parents=True,exist_ok=False)
    joblib.dump(model,output/'model.joblib')
    contract={'model_version':'UCI attendance and grades research / '+run_id,'features':FEATURES,
        'model_sha256':hashlib.sha256((output/'model.joblib').read_bytes()).hexdigest(),
        'threshold':threshold,'dataset':'UCI Student Performance — Portuguese course only',
        'source_url':'https://archive.ics.uci.edu/dataset/320/student-performance',
        'doi':'10.24432/C5TG7T','license':'CC BY 4.0','attribution':'Cortez, P. (2008). Student Performance. UCI Machine Learning Repository.',
        'source_csv_sha256':hashlib.sha256(csv).hexdigest(),'rows':len(frame),
        'target':'G3 * 5 < 75; source-grade percentage, not DepEd report-card grade',
        'source_grade_scale':'0–20; multiplied by 5 for a percentage representation only',
        'attendance_definition':'Source absence count; no attendance denominator is invented.',
        'attendance_cutoff_verified':False,'school_validated':False,'allowed_context':'DEMO_REPLAY',
        'limitations':['The source does not date absence accumulation; prospective early-warning performance is not established.',
            'Portuguese secondary-school marks are not interchangeable with DepEd transmuted grades.',
            'This model is restricted to explicitly registered research presentation records and authorized test SMS.',
            'The approved future DepEd subject-grade-below-75 target remains a separate unvalidated scope.'],
        'ranges':{key:{'min':float(x[:,i].min()),'max':float(x[:,i].max())} for i,key in enumerate(FEATURES)}}
    (output/'contract.json').write_text(json.dumps(contract,indent=2,ensure_ascii=False),encoding='utf-8')
    report={'run_id':run_id,'selected_model':selected,'cv_average_precision':cv_results,'threshold':threshold,
        'split_rows':{k:len(v) for k,v in [('train',train),('validation',validation),('test',test)]},
        'split_indices':{k:v.tolist() for k,v in [('train',train),('validation',validation),('test',test)]},
        'validation_threshold_selection':evaluate(model,validation,threshold),'held_out_test':evaluate(model,test,threshold),
        'held_out_dummy':evaluate(baseline,test,.5),'school_validated':False,'integration_performed':False,
        'interpretation':'Retrospective source-dataset research evaluation. This does not establish future DepEd-grade prediction accuracy.'}
    (output/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    (output/'source-description.txt').write_bytes(description)
    (output/'student-por.csv').write_bytes(csv)
    lines=['# Attendance and grades research model','',contract['attribution'],contract['source_url'],'',
        '**Scope: authorized research demonstration, not a school-validated predictor.**','',
        'Target: '+contract['target'], 'Features: '+', '.join(FEATURES),'',
        '| Metric | Held-out model | Dummy |','| --- | ---: | ---: |']
    for key,value in report['held_out_test'].items():lines.append(f'| {key} | {value:.4f} | {report["held_out_dummy"][key]:.4f} |')
    lines+=['','## Limitations','']+['- '+v for v in contract['limitations']]
    lines+=['','One course is used to avoid the overlapping students across Math/Portuguese. Candidate selection uses training CV; threshold selection uses validation. Held-out rows are excluded from fitting. Repeatedly tuning against this test set would reuse the benchmark.']
    (output/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({'run_id':run_id,'folder':str(output),'model_sha256':contract['model_sha256'],
        'contract_sha256':hashlib.sha256((output/'contract.json').read_bytes()).hexdigest(),'metrics':report['held_out_test'],
        'baseline':report['held_out_dummy'],'threshold':threshold,'model':selected}))


if __name__=='__main__':main()
