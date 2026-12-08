"""Attendance + finalized-grade preparation; no model call or invented label."""
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.utils import timezone
from ..models import AttendanceDayReview,AttendanceRecord,GradingPeriod,EarlyWarningDemoScenario

TARGET='next_subject_grade_below_75'
FEATURE_NAMES=('attendance_rate','current_subject_grade')


def report_for(book,*,at=None,target_period=None):
    at=at or timezone.now()
    if timezone.is_naive(at) or at>timezone.now():raise ValidationError('Use a current or previous timezone-aware observation time.')
    period=book.period
    report={'book':book,'target':TARGET,'threshold':75,'as_of':at,'target_period':target_period,
        'rows':[],'messages':[],'data_ready_count':0,'prediction_ready':False,
        'model_ready':False,'model_scope':'Attendance and grades','training_gate':'No verified model package has been selected for this target.'}
    def issue(text):
        if text not in report['messages']:report['messages'].append(text)
    if book.profile=='KINDER':issue('Kindergarten uses separate developmental assessment; it is outside this numeric-grade target.')
    if EarlyWarningDemoScenario.objects.filter(gradebook=book).exists():
        issue('This existing submission-model test record is historical replay, not a prospective attendance-and-grades record.')
    if not period.start_date or not period.end_date:
        issue('Configure the source grading period start and end dates.')
    elif period.end_date>timezone.localtime(at).date():
        issue('The source grading period has not finished at this observation time.')
    if target_period is None:
        target_period=GradingPeriod.objects.filter(school_year_id=period.school_year_id,grading_scheme=period.grading_scheme,
            order=period.order+1).first()
        report['target_period']=target_period
    if not target_period:issue('Configure the immediately following grading period.')
    elif (target_period.school_year_id!=period.school_year_id or target_period.grading_scheme!=period.grading_scheme
            or target_period.order!=period.order+1):issue('Choose the immediately following period in the same school year and scheme.')
    elif not target_period.start_date or not target_period.end_date:issue('Configure the following grading period dates.')
    elif target_period.start_date<=timezone.localtime(at).date() or (period.end_date and target_period.start_date<=period.end_date):
        issue('The target period must start after the observation time and source period.')
    source=book.academic_observations.filter(observed_at__lte=at).first()
    report['observation']=source
    source_members={};observed_payload={}
    if source:
        try:
            source.verify_integrity()
            if not isinstance(source.payload,dict):raise ValidationError('Invalid academic evidence.')
            if source.payload.get('period_start')!=(period.start_date.isoformat() if period.start_date else None) or source.payload.get('period_end')!=(period.end_date.isoformat() if period.end_date else None):
                raise ValidationError('The period dates changed after this observation.')
            source_members={row['student_id']:row for row in source.payload['students']}
            observed_payload=source.payload
        except (ValidationError,KeyError,TypeError):
            source_members={};issue('The recorded academic evidence could not be verified. Review its source.')
        if not observed_payload.get('transmutation_configured'):issue('Configure the confirmed transmutation policy; Initial Grade is not the finalized subject grade.')
        if not observed_payload.get('finalized'):issue('Finalize the complete source class record under the confirmed grading policy.')
    else:issue('Capture the current academic records. No earlier grade knowledge will be fabricated.')
    latest_reviews={}
    if period.start_date and period.end_date and period.end_date>=period.start_date:
        if (period.end_date-period.start_date).days>366:issue('Review an observation period of at most 367 calendar days.')
        else:
            for entry in AttendanceDayReview.objects.filter(section=book.section,school_date__range=[period.start_date,period.end_date],reviewed_at__lte=at).order_by('school_date','-version'):
                if entry.school_date in latest_reviews:continue
                try:entry.verify_integrity()
                except ValidationError:issue('An attendance review failed its integrity check.');continue
                latest_reviews[entry.school_date]=entry
            expected=(period.end_date-period.start_date).days+1
            report['unclassified_dates']=expected-len(latest_reviews)
            if report['unclassified_dates']:issue(f"Classify {report['unclassified_dates']} remaining calendar date(s) as school/non-school days; weekends and holidays are not inferred.")
    qr={(row.student_id,row.attendance_date) for row in AttendanceRecord.objects.filter(section=book.section,
        attendance_date__gte=period.start_date or timezone.localdate(),attendance_date__lte=period.end_date or timezone.localdate(),time_in__lte=at)}
    members=book.enrollments.filter(is_active=True).select_related('student')
    for enrollment in members:
        reasons=[];present=absent=unknown=school_days=0
        for review in latest_reviews.values():
            if not review.is_school_day:continue
            school_days+=1
            status=review.statuses.get(str(enrollment.student_id),'UNKNOWN')
            if status=='ABSENT' and (enrollment.student_id,review.school_date) in qr:
                reasons.append('A confirmed absence conflicts with saved QR attendance.');unknown+=1
            elif status=='PRESENT':present+=1
            elif status=='ABSENT':absent+=1
            else:unknown+=1
        if not school_days:reasons.append('No verified school-day attendance is available.')
        if unknown:reasons.append(f'{unknown} school-day attendance record(s) remain unknown.')
        academic=source_members.get(enrollment.student_id,{})
        grade=academic.get('subject_grade')
        if grade is None or not academic.get('complete'):reasons.append('A complete numeric subject grade is not available in the captured evidence.')
        if grade is not None and (type(grade) not in {int,float} or not 0<=grade<=100):reasons.append('The captured subject grade is invalid.');grade=None
        attendance=present/school_days if school_days and not unknown else None
        ready=not report['messages'] and not reasons
        report['rows'].append({'student':enrollment.student,'student_id':enrollment.student_id,'enrollment_id':enrollment.pk,
            'present':present,'absent':absent,'unknown':unknown,'school_days':school_days,
            'attendance_percent':round(attendance*100,2) if attendance is not None else None,
            'features':{'attendance_rate':attendance,'current_subject_grade':grade},'data_ready':ready,'messages':list(dict.fromkeys(reasons))})
    report['data_ready_count']=sum(row['data_ready'] for row in report['rows'])
    return report
