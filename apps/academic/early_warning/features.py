"""Date-safe, read-only adapter matching the OULAD submission-only features."""
from datetime import date, datetime, timedelta
from django.core.exceptions import ValidationError
from django.utils import timezone
from ..grade_services import grade_rows
from .contract import CUTOFF_DAY,MAPPING_VERSION,MODEL_SHA256,CONTRACT_SHA256,FEATURE_NAMES,PHT,cutoff_boundary,load_contract,validate_features,outside_reference
from .sources import source_payload
from .integrity import digest


def _build_readiness(book,*,now=None,replay=False):
    now=now or timezone.now()
    if timezone.is_naive(now):raise ValueError('Use an aware observation timestamp.')
    assessments,current_rows=grade_rows(book)
    people={row['enrollment'].pk:{'enrollment_id':row['enrollment'].pk,'student_id':row['student'].pk,
                                 'student':row['student'],'features':None,'messages':[]} for row in current_rows}
    report={'book':book,'mapping_version':MAPPING_VERSION,'model_sha256':MODEL_SHA256,'contract_sha256':CONTRACT_SHA256,
            'cutoff_day':CUTOFF_DAY,'observation_start':book.period.start_date,'cutoff_date':None,'available_after':None,
            'source_state':None,'rows':[],'messages':[],'ready_count':0,'frozen_count':0}
    def blocked(code,message):
        report['status']=code;report['messages']=[message]
        report['rows']=[{**person,'status':code,'messages':[message]} for person in people.values()]
        return report
    if replay:
        from ..models import EarlyWarningDemoScenario
        if not EarlyWarningDemoScenario.objects.filter(gradebook=book).exists():
            return blocked('DATA_REVIEW','Replay is allowed only for a registered DEMO class record.')
    report['evaluation_context']='DEMO_REPLAY' if replay else 'LIVE'
    try:contract=load_contract()
    except (ValueError,OSError) as error:return blocked('MODEL_UNAVAILABLE',str(error))
    report['model_version']=contract['model_version']
    if book.profile=='KINDER' or book.section.grade_level.department=='KINDER':return blocked('UNSUPPORTED_COHORT','Kindergarten developmental assessments are not inputs to this model.')
    if book.period.school_year_id!=book.section.school_year_id:return blocked('DATA_REVIEW','The class and period school years do not match.')
    start,end=book.period.start_date,book.period.end_date
    if not start or not end:return blocked('MISSING_PERIOD_DATES','Configure confirmed period start/end dates. Do not infer them from a score or the first assessment.')
    cutoff=start+timedelta(days=CUTOFF_DAY);boundary=cutoff_boundary(cutoff)
    report.update(cutoff_date=cutoff,available_after=boundary+timedelta(microseconds=1))
    if end<cutoff:return blocked('UNSUPPORTED_WINDOW','This period does not contain the trained 56-calendar-day observation window.')
    if now<=boundary:return blocked('OBSERVATION_NOT_COMPLETE','The complete Philippine day-56 observation window has not elapsed.')
    source=book.early_warning_sources.first() if replay else book.early_warning_sources.filter(observed_at__lte=boundary).first()
    if not source:return blocked('HISTORICAL_UNVERIFIED','No source evidence was captured by this cutoff. Current dates cannot be backdated into historical knowledge.')
    try:source.verify_integrity()
    except ValidationError:return blocked('SOURCE_INTEGRITY_FAILED','The stored cutoff source failed its integrity check; do not score it.')
    payload=source.payload
    if payload.get('period')!={'start':start.isoformat(),'end':end.isoformat(),'scheme':book.period.grading_scheme}:
        return blocked('WINDOW_CHANGED','The current period configuration differs from the recorded cutoff window. Existing snapshots are retained for review.')
    latest=book.early_warning_sources.first()
    try:latest.verify_integrity()
    except ValidationError:return blocked('SOURCE_INTEGRITY_FAILED','The latest source evidence failed its integrity check.')
    if digest(source_payload(book,assessments,current_rows))!=latest.payload_hash:
        return blocked('SOURCE_NOT_CAPTURED','Academic source changes have not been journaled. Capture the current baseline; historical dates will not be fabricated.')
    report['source_state']=source
    recorded_day=source.observed_at.astimezone(PHT).date()
    roster=payload.get('enrollments',[]);definitions=payload.get('assessments',[])
    if len({r['id'] for r in roster})!=len(roster) or len({a['id'] for a in definitions})!=len(definitions):
        return blocked('DATA_REVIEW','Duplicate roster or assessment identities were found in the source.')
    due=[]
    try:
        for task in definitions:
            if task['category'] not in {'WW','PT'}:continue
            assigned=date.fromisoformat(task['assigned_on']);deadline=date.fromisoformat(task['due_on'])
            if deadline<assigned or assigned<start or deadline>end:raise ValueError('An assessment date is outside its verified period.')
            if deadline<=cutoff:due.append((task,assigned,deadline))
    except (ValueError,KeyError,TypeError) as error:return blocked('DATA_REVIEW',str(error))
    submissions={}
    for entry in payload.get('submissions',[]):
        key=(entry['enrollment_id'],entry['assessment_id'])
        if key in submissions:return blocked('DATA_REVIEW','Duplicate student-assessment submission identity.')
        submissions[key]=entry
    # Historical cutoff membership is the authority; later additions/transfers
    # never become retrospective missing work or disappear from older evidence.
    from ..models import GradeEnrollment,EarlyWarningFeatureSnapshot
    enrollments={e.pk:e for e in GradeEnrollment.objects.filter(pk__in=[r['id'] for r in roster],gradebook=book).select_related('student')}
    frozen={s.enrollment_id:s.pk for s in EarlyWarningFeatureSnapshot.objects.filter(enrollment__gradebook=book,cutoff_date=cutoff,mapping_version=MAPPING_VERSION,model_sha256=MODEL_SHA256)}
    for member in roster:
        enrollment=enrollments.get(member['id'])
        if enrollment is None or enrollment.student_id!=member['student_id']:return blocked('DATA_REVIEW','A permanent student/roster identity no longer matches its source.')
        row={'enrollment_id':enrollment.pk,'student_id':enrollment.student_id,'student':enrollment.student,'features':None,'messages':[],
             'due_count':len(due),'source_state_id':source.pk,'snapshot_id':frozen.get(enrollment.pk)}
        if member['student_status']!='ACTIVE' or member['student_section_id']!=book.section_id:
            row.update(status='NOT_ENROLLED_AT_CUTOFF',messages=['This learner was not active in this class at the cutoff. No missing-work prediction is produced.']);report['rows'].append(row);continue
        completed=[];unknown=[];errors=[]
        for task,assigned,deadline in due:
            entry=submissions.get((enrollment.pk,task['id']))
            if not entry or not entry.get('score_id'):errors.append('A student-assessment tracking row is missing.');continue
            try:
                status=entry['status'];submitted=date.fromisoformat(entry['submitted_on']) if entry['submitted_on'] else None
                as_of=date.fromisoformat(entry['as_of']) if entry['as_of'] else None
                reviewed=datetime.fromisoformat(entry['reviewed_at']) if entry.get('reviewed_at') else None
                if reviewed and (timezone.is_naive(reviewed) or reviewed>source.observed_at):raise ValueError('Submission knowledge time is inconsistent with its source.')
                if status=='SUBMITTED':
                    if submitted is None or as_of is not None or not assigned<=submitted<=recorded_day:raise ValueError('Submitted work needs a valid actual date known by the cutoff.')
                    if submitted<=cutoff:completed.append((task['id'],submitted,deadline))
                    else:unknown.append(task['id'])
                elif status=='NOT_SUBMITTED':
                    if submitted is not None or as_of is None or not assigned<=as_of<=recorded_day:raise ValueError('Non-submission needs a valid dated confirmation.')
                    if as_of<cutoff:unknown.append(task['id'])
                elif status=='UNKNOWN':
                    if submitted or as_of:raise ValueError('Unknown submission must not contain a fabricated date.')
                    unknown.append(task['id'])
                else:raise ValueError('Unsupported submission status.')
            except (ValueError,KeyError,TypeError) as error:errors.append(str(error))
        if errors:row.update(status='DATA_REVIEW',messages=sorted(set(errors)))
        elif unknown:row.update(status='UNKNOWN_SUBMISSIONS',messages=[f'{len(unknown)} due assessment(s) lack cutoff-complete submission evidence. Unknown is not confirmed missing work.'],unknown_assessment_ids=unknown)
        else:
            count=len(due);done=len(completed);days=[item[1] for item in completed]
            features=dict(zip(FEATURE_NAMES,[count,done,done/count if count else None,(cutoff-max(days)).days if days else None,
                 sum(submitted<=deadline for _,submitted,deadline in completed)/count if count else None,
                 sum((submitted-deadline).days for _,submitted,deadline in completed)/done if done else None,
                 (max(days)-min(days)).days if done>=2 else None]))
            try:validate_features(features)
            except ValueError as error:row.update(status='DATA_REVIEW',messages=[str(error)])
            else:
                outside=outside_reference(features,contract)
                row.update(features=features,provenance={'due_assessment_ids':[a['id'] for a,_,_ in due],
                           'completed_assessment_ids':[a for a,_,_ in completed],'source_payload_hash':source.payload_hash},outside_reference=outside)
                if not count:row.update(status='NO_ASSESSMENTS_DUE',messages=['No supported non-exam assessments were due; no signal is produced.'])
                elif outside:row.update(status='OUTSIDE_REFERENCE',messages=['Inputs are outside the frozen training reference. No quizzes are capped, removed or rescaled to force a match.'])
                else:row.update(status='READY',messages=['Verified inputs are ready for controlled OULAD research integration.'])
        report['rows'].append(row)
    historical_ids={r['id'] for r in roster}
    for key,person in people.items():
        if key not in historical_ids:report['rows'].append({**person,'status':'NOT_IN_CUTOFF_ROSTER','messages':['Added after the verified cutoff roster; not treated as missing work.']})
    report['ready_count']=sum(row['status']=='READY' for row in report['rows'])
    report['frozen_count']=sum(bool(row.get('snapshot_id')) for row in report['rows'])
    report['status']='READY' if report['rows'] and all(row['status']=='READY' for row in report['rows']) else 'REVIEW_REQUIRED'
    return report


STATUS_LABELS={
    'READY':'Inputs ready','MODEL_UNAVAILABLE':'Model package unavailable','UNSUPPORTED_COHORT':'Unsupported assessment type',
    'DATA_REVIEW':'Review source data','MISSING_PERIOD_DATES':'Period dates required','UNSUPPORTED_WINDOW':'Unsupported observation window',
    'OBSERVATION_NOT_COMPLETE':'Observation window not complete','HISTORICAL_UNVERIFIED':'Historical evidence unavailable',
    'SOURCE_INTEGRITY_FAILED':'Evidence integrity check failed','WINDOW_CHANGED':'Period configuration changed',
    'SOURCE_NOT_CAPTURED':'Source update needs capture','NOT_ENROLLED_AT_CUTOFF':'Not active in this class at cutoff',
    'UNKNOWN_SUBMISSIONS':'Review submission evidence','NO_ASSESSMENTS_DUE':'No assessments due',
    'OUTSIDE_REFERENCE':'Outside training reference','NOT_IN_CUTOFF_ROSTER':'Added after cutoff','REVIEW_REQUIRED':'Review required'
}


def build_readiness(book,*,now=None,replay=False):
    report=_build_readiness(book,now=now,replay=replay)
    report['status_label']=STATUS_LABELS[report['status']]
    for row in report['rows']:row['status_label']=STATUS_LABELS[row['status']]
    return report
