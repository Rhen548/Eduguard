"""Research presentation: saved grade/attendance records -> real ML -> same cases/SMS."""
import json,os,subprocess
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.utils import timezone
from ..models import (Gradebook,SchoolYear,GradeLevel,ClassSection,Subject,TeachingAssignment,GradingPeriod,
    GradeEnrollment,Student,GradeAssessment,GradeScore,AttendanceDayReview,AttendanceRecord,
    EarlyWarningDemoScenario,EarlyWarningSourceState,EarlyWarningFeatureSnapshot,EarlyWarningModelPrediction,GradePolicy)
from ..grade_services import grade_rows,save_results
from .services import accessible_books
from .integrity import digest
from .research_contract import MODEL_SHA,CONTRACT_SHA,contract,validate_features,validate_output,mapping,evaluation


def registration(book):
    scenario=EarlyWarningDemoScenario.objects.filter(gradebook=book).first()
    if not scenario:return None
    try:value=json.loads(scenario.description)
    except (ValueError,TypeError):return None
    return value if isinstance(value,dict) and value.get('kind')=='attendance_grade_research_v1' else None


def readiness(book):
    spec=contract();meta=registration(book)
    if not meta:raise ValidationError('Choose a registered attendance-and-grades research presentation record.')
    previous=Gradebook.objects.select_related('period','section','subject').filter(pk=meta.get('previous_gradebook_id'),
        section_id=book.section_id,subject_id=book.subject_id,period__order=book.period.order-1).first()
    if previous is None:raise ValidationError('The preceding research class record does not match this subject and section.')
    _,current=grade_rows(book);_,earlier=grade_rows(previous)
    earlier={row['student'].pk:row for row in earlier}
    reviews={};issues=[]
    start,end=previous.period.start_date,book.period.end_date
    if not start or not end or end<start or (end-start).days>366:raise ValidationError('Configure a supported research observation window.')
    for review in AttendanceDayReview.objects.filter(section=book.section,school_date__range=[start,end]).order_by('school_date','-version'):
        if review.school_date in reviews:continue
        try:review.verify_integrity()
        except ValidationError:issues.append('An attendance review failed verification.');continue
        reviews[review.school_date]=review
    if len(reviews)!=(end-start).days+1:issues.append('Classify every research-calendar date and review the school-day attendance first.')
    qr={(r.student_id,r.attendance_date) for r in AttendanceRecord.objects.filter(section=book.section,attendance_date__range=[start,end])}
    rows=[];inputs={}
    for row in current:
        student=row['student'];old=earlier.get(student.pk);messages=list(dict.fromkeys(issues));absences=0
        for review in reviews.values():
            if not review.is_school_day:continue
            state=review.statuses.get(str(student.pk),'UNKNOWN')
            if state not in {'PRESENT','ABSENT'}:messages.append('Review unknown school-day attendance.')
            if state=='ABSENT':
                if (student.pk,review.school_date) in qr:messages.append('A reviewed absence conflicts with a QR attendance record.')
                absences+=1
        features=None
        if not old or old['initial_grade'] is None or row['initial_grade'] is None:messages.append('Complete both periods of research assessment scores.')
        else:
            features={'absence_count':absences,'previous_grade_percent':float(old['initial_grade']),'current_grade_percent':float(row['initial_grade'])}
            try:validate_features(features)
            except ValueError as error:messages.append(str(error))
        if not messages:inputs[str(row['enrollment'].pk)]=features
        rows.append({'student':student,'enrollment':row['enrollment'],'features':features,'messages':list(dict.fromkeys(messages)),
            'status':'READY' if not messages else 'REVIEW_REQUIRED'})
    return {'book':book,'previous':previous,'rows':rows,'inputs':inputs,'ready_count':len(inputs),
        'observation_start':start,'cutoff_date':end,'evaluation_context':'DEMO_REPLAY','status_label':'Research inputs ready' if len(inputs)==len(rows) and rows else 'Review research inputs',
        'messages':['Research replay: absence timing in the source is unverified; source-grade percentages are not DepEd report-card grades.'],
        'reviews':reviews,'contract':spec,'evaluation':evaluation(),'research_mode':True}


def score(features):
    validate_features(features)
    root=Path(settings.BASE_DIR)/'ml_training'
    python=root/('.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python')
    environment={key:value for key,value in os.environ.items() if key.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','USERPROFILE','HOMEDRIVE','HOMEPATH'}}
    environment.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    try:result=subprocess.run([str(python),'-I','-B',str(root/'attendance_grade_worker.py')],input=json.dumps({'features':features}),
        capture_output=True,text=True,timeout=30,cwd=root,env=environment,**({'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}))
    except (OSError,subprocess.TimeoutExpired) as error:raise ValidationError('The research model could not run; existing records were retained.') from error
    if result.returncode or len(result.stdout)>65536:raise ValidationError('Research inference did not return a verified result.')
    try:return validate_output(json.loads(result.stdout))
    except (ValueError,TypeError) as error:raise ValidationError('Research model output could not be verified.') from error


def analyze(user,book_pk):
    if not settings.EARLY_WARNING_INTEGRATION_ENABLED:raise ValidationError('Model integration is disabled; saved records were retained.')
    with transaction.atomic():
        book=accessible_books(user).get(pk=book_pk)
        Gradebook.objects.select_for_update().get(pk=book_pk)
        book=accessible_books(user).get(pk=book_pk)
        report=readiness(book)
        if not report['inputs']:raise ValidationError('No verified research inputs are ready. Review the assessment and attendance records.')
        payload={'schema':'attendance-grade-research-v1','gradebook_id':book.pk,'book_version':book.version,
            'previous_gradebook_id':report['previous'].pk,'research_only':True,
            'enrollments':[{'id':r['enrollment'].pk,'student_id':r['student'].pk} for r in report['rows']],
            'inputs':report['inputs'],'attendance_reviews':{day.isoformat():review.pk for day,review in report['reviews'].items()},
            'current_academic_observation':book.academic_observations.first().pk if book.academic_observations.exists() else None,
            'previous_academic_observation':report['previous'].academic_observations.first().pk if report['previous'].academic_observations.exists() else None}
        fingerprint=digest(payload)
        source=book.early_warning_sources.filter(payload_hash=fingerprint,action='research_inputs_verified').first()
        if source:source.verify_integrity()
        else:source=EarlyWarningSourceState.objects.create(gradebook=book,book_version=book.version,payload=payload,payload_hash=fingerprint,
            observed_at=timezone.now(),observed_by=user,action='research_inputs_verified')
        results=[]
        for row in report['rows']:
            if row['status']!='READY':continue
            snapshot=EarlyWarningFeatureSnapshot.objects.filter(enrollment=row['enrollment'],cutoff_date=report['cutoff_date'],mapping_version=mapping(row['features']),model_sha256=MODEL_SHA).first()
            if snapshot:snapshot.verify_integrity();snapshot.clean()
            else:snapshot=EarlyWarningFeatureSnapshot.objects.create(enrollment=row['enrollment'],source_state=source,
                observation_start=report['observation_start'],cutoff_date=report['cutoff_date'],mapping_version=mapping(row['features']),
                model_sha256=MODEL_SHA,contract_sha256=CONTRACT_SHA,features=row['features'],provenance={'research_only':True,'source_payload_hash':fingerprint},
                evaluation_context='DEMO_REPLAY',created_at=timezone.now(),created_by=user)
            prediction=EarlyWarningModelPrediction.objects.filter(snapshot=snapshot,model_sha256=MODEL_SHA).first()
            if prediction:prediction.verify_integrity();prediction.clean()
            else:
                output=score(snapshot.features)
                prediction=EarlyWarningModelPrediction.objects.create(snapshot=snapshot,model_sha256=MODEL_SHA,model_version=output['model_version'],
                    model_score=output['uncalibrated_model_score'],threshold=output['research_threshold'],flagged=output['research_prediction']=='non_success',
                    output=output,created_at=timezone.now(),created_by=user)
            from .automation import apply_prediction
            apply_prediction(prediction,user);results.append(prediction)
        return results


@transaction.atomic
def prepare(user,teacher):
    from ..views import user_role
    from uuid import uuid4
    if not user.is_active or user_role(user)!='admin':raise PermissionDenied
    if not teacher.is_active or teacher.role!='TEACHER':raise ValidationError('Choose an active Teacher.')
    contract()
    today=timezone.localdate();start=today-timedelta(days=60);token=uuid4().hex[:6].upper()
    year,_=SchoolYear.objects.get_or_create(name='ML Research '+today.strftime('%Y%m%d'),defaults={'is_active':False,'start_date':start,'end_date':today+timedelta(days=60)})
    grade=GradeLevel.objects.get(level_order=7)
    section=ClassSection.objects.create(name='ML Presentation '+token,school_year=year,grade_level=grade,adviser=teacher)
    subject=Subject.objects.create(code='ML-'+token,name='Attendance and Grades Research '+token)
    TeachingAssignment.objects.create(teacher=teacher,section=section,subject=subject)
    periods=[]
    for order,a,b in [(1,start,today-timedelta(days=31)),(2,today-timedelta(days=30),today),(3,today+timedelta(days=1),today+timedelta(days=60))]:
        period,_=GradingPeriod.objects.get_or_create(school_year=year,order=order,defaults={'name':'Research Period '+str(order),'start_date':a,'end_date':b,'grading_scheme':'QUARTER'})
        periods.append(period)
    # These are visibly simulated study records, not an official policy change.
    policy=GradePolicy.objects.filter(is_default=True).first()
    books=[Gradebook.objects.create(teacher=teacher,subject=subject,section=section,period=p,profile='MATH_SCIENCE',policy=policy) for p in periods[:2]]
    EarlyWarningDemoScenario.objects.create(gradebook=books[0],created_by=user,description=json.dumps({'kind':'research_previous','simulation':True}))
    EarlyWarningDemoScenario.objects.create(gradebook=books[1],created_by=user,description=json.dumps({'kind':'attendance_grade_research_v1','previous_gradebook_id':books[0].pk,'simulation':True,'source':'UCI research proxy; not observed school outcomes'}))
    people=[]
    profiles=[('Amara',90,90,0),('Basil',65,60,6),('Celia',45,40,12)]
    for index,(name,prior,current,absence) in enumerate(profiles):
        from uuid import uuid4
        student=Student.objects.create(lrn=str(900000000000+int(uuid4().hex[:10],16)%99000000000),first_name=name,last_name='Research Learner',section=section)
        people.append((student,absence))
        for book,value in zip(books,[prior,current]):
            enrollment=GradeEnrollment.objects.create(gradebook=book,student=student)
            for category in ['WW','PT','QA']:
                task=book.assessments.filter(category=category).first()
                if not task:task=GradeAssessment.objects.create(gradebook=book,title='Research '+category,category=category,max_score=100,
                    assessment_date=book.period.start_date,due_date=book.period.end_date)
                GradeScore.objects.create(assessment=task,enrollment=enrollment,raw_score=value,recorded_by=teacher,recorded_at=timezone.now())
    roster=[student.pk for student,_ in people];school_index=0
    for offset in range((today-start).days+1):
        day=start+timedelta(days=offset);school=day.weekday()<5
        if school:school_index+=1
        states={str(student.pk):'ABSENT' if school and school_index<=absence else 'PRESENT' if school else 'UNKNOWN' for student,absence in people}
        AttendanceDayReview.objects.create(section=section,school_date=day,version=1,is_school_day=school,roster=roster,statuses=states,
            reason='Explicit simulated calendar and attendance for the approved research presentation; not official school attendance.',reviewed_by=user,reviewed_at=timezone.now())
    for book in books:save_results(book,actor=user)
    return books[1]
