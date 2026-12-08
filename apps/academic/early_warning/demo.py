"""Explicit simulated school inputs; real frozen-model inference, no fake clock."""
from datetime import timedelta
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.utils import timezone
from ..models import (SchoolYear,GradeLevel,ClassSection,Subject,TeachingAssignment,GradingPeriod,
    Gradebook,GradeEnrollment,GradeAssessment,GradeScore,Student,EarlyWarningDemoScenario,GradePolicy)
from ..grade_services import save_results,scoped_policy
from ..views import user_role


@transaction.atomic
def prepare_demo(actor,teacher):
    if user_role(actor)!='admin':raise PermissionDenied('Principal access is required to prepare demonstration records.')
    if not teacher.is_active or teacher.role!='TEACHER':raise ValidationError('Choose an existing active Teacher.')
    previous=EarlyWarningDemoScenario.objects.filter(gradebook__subject__code='DEMO-AI-MATH').select_related('gradebook').first()
    if previous:return previous.gradebook
    start=timezone.localdate()-timedelta(days=90)
    year=SchoolYear.objects.create(name='DEMO AI '+str(timezone.localdate().year),start_date=start,end_date=timezone.localdate(),is_active=False)
    grade=GradeLevel.objects.get(level_order=7)
    section=ClassSection.objects.create(name='DEMO - AI Presentation',school_year=year,grade_level=grade,adviser=teacher)
    subject=Subject.objects.create(code='DEMO-AI-MATH',name='Mathematics - DEMO AI')
    TeachingAssignment.objects.create(teacher=teacher,subject=subject,section=section)
    period=GradingPeriod.objects.create(name='DEMO AI - simulated 56-day window',school_year=year,order=1,
        grading_scheme='QUARTER',start_date=start,end_date=start+timedelta(days=89))
    policy=scoped_policy(GradePolicy.objects.filter(is_default=True).first(),actor)
    book=Gradebook.objects.create(teacher=teacher,subject=subject,section=section,period=period,profile='MATH_SCIENCE',policy=policy)
    EarlyWarningDemoScenario.objects.create(gradebook=book,created_by=actor,
        description='Synthetic learner submissions for presentation only. Historical dates are simulated, source evidence is recorded now. Real inference uses the unchanged frozen OULAD model; no claim of past school knowledge is made.')
    tasks=[GradeAssessment.objects.create(gradebook=book,title=title,category=category,max_score=maximum,
             assessment_date=start+timedelta(days=assigned),due_date=start+timedelta(days=due))
           for title,category,maximum,assigned,due in [('DEMO Written Work 1','WW',20,5,15),('DEMO Performance Task 1','PT',50,25,35),('DEMO Examination','QA',50,45,55)]]
    for index,name in enumerate(['Amihan','Bayani','Clara']):
        student=Student.objects.create(lrn='99999997000'+str(index+1),first_name=name,last_name='DEMO AI Learner',section=section)
        enrollment=GradeEnrollment.objects.create(gradebook=book,student=student)
        for task in tasks:
            submitted=(index==0) or (index==2 and task.category=='WW') or task.category=='QA'
            day=12 if task.category=='WW' else 32 if task.category=='PT' else 53
            GradeScore.objects.create(assessment=task,enrollment=enrollment,raw_score=(18 if task.category=='WW' else 45 if task.category=='PT' else 40) if submitted else None,
                submission_status='SUBMITTED' if submitted else 'NOT_SUBMITTED',submitted_on=start+timedelta(days=day) if submitted else None,
                submission_as_of=None if submitted else start+timedelta(days=56),submission_recorded_at=timezone.now(),submission_recorded_by=teacher,
                recorded_by=teacher,recorded_at=timezone.now())
    save_results(book,actor=actor)
    return book
