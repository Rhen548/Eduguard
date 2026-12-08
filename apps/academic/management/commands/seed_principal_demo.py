"""Explicit, additive walkthrough data. Never runs on page requests or migrations."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.academic.models import (SchoolYear, GradeLevel, ClassSection, Student, Subject,
    TeachingAssignment, GradingPeriod, Gradebook, GradeEnrollment, GradeAssessment,
    GradeScore, GradePolicy, AttendanceRecord, LearningRequirement, RequirementRecord,
    RequirementStatusChange)
from apps.academic.grade_services import save_results, grade_rows
from apps.academic.principal_dashboard import DEMO_SECTION
from apps.academic.school_admin_views import _log


class Command(BaseCommand):
    help='Add clearly labeled DEMO walkthrough records without deleting records or changing accounts/passwords.'

    def add_arguments(self,parser):
        parser.add_argument('--teacher-id',type=int,help='Use an existing active Teacher account.')

    @transaction.atomic
    def handle(self,*args,**options):
        years=list(SchoolYear.objects.filter(is_active=True))
        if len(years)!=1:raise CommandError('Configure exactly one active school year first.')
        year=years[0];today=timezone.localdate();now=timezone.now()
        teachers=get_user_model().objects.filter(role='TEACHER',is_active=True,is_superuser=False)
        teacher=teachers.filter(pk=options['teacher_id']).first() if options.get('teacher_id') else teachers.filter(teaching_assignments__is_active=True).order_by('pk').distinct().first() or teachers.order_by('pk').first()
        actor=get_user_model().objects.filter(Q(role='ADMIN')|Q(is_superuser=True),is_active=True).order_by('-is_superuser','pk').first()
        grade=GradeLevel.objects.filter(level_order=7).first() or GradeLevel.objects.filter(level_order__gte=1,level_order__lte=10).order_by('level_order').first()
        if not teacher or not actor or not grade:raise CommandError('An active Principal, existing Teacher and numeric grade level are required.')
        periods=GradingPeriod.objects.filter(school_year=year,order__gte=1,order__lte=4).order_by('order')
        period=next((p for p in periods if not p.start_date or p.start_date<=today),None)
        if not period:raise CommandError('Configure a quarterly grading period that has started in this school year first.')
        assessment_day=min(today,period.end_date or today,year.end_date or today)
        if assessment_day<(period.start_date or year.start_date or assessment_day):raise CommandError('Configured school-year/quarter dates do not support a past assessment date.')
        created=[]
        def obtain(model,defaults=None,**lookup):
            obj,new=model.objects.get_or_create(**lookup,defaults=defaults or {})
            if new:created.append(model.__name__)
            return obj,new
        section,_=obtain(ClassSection,name=DEMO_SECTION,grade_level=grade,school_year=year,defaults={'adviser':teacher})
        subject,_=obtain(Subject,code='DEMO-MATH',defaults={'name':'Mathematics','is_active':True})
        if subject.name!='Mathematics':raise CommandError('DEMO-MATH already exists with a different subject name; no records were changed.')
        obtain(TeachingAssignment,teacher=teacher,subject=subject,section=section)
        students=[]
        for index,name in enumerate(['Ariana','Benito','Clara'],1):
            student,new=obtain(Student,lrn=f'99999998000{index}',defaults={'first_name':name,'last_name':'DEMO Learner','section':section})
            if not student.last_name.startswith('DEMO '):raise CommandError('A reserved demo LRN is already in use by another student. No records were changed.')
            students.append(student)
        book,new_book=obtain(Gradebook,subject=subject,section=section,period=period,defaults={'teacher':teacher,'profile':'MATH_SCIENCE','policy':GradePolicy.objects.filter(is_default=True).first()})
        if book.teacher_id!=teacher.pk:raise CommandError('The existing demo gradebook belongs to another Teacher. Use its teacher-id; no records were changed.')
        if book.is_finalized:raise CommandError('The demo gradebook is finalized. Reopen it through the Teacher workflow before adding walkthrough data.')
        before_grades=len(created)
        enrollments=[obtain(GradeEnrollment,gradebook=book,student=s)[0] for s in students]
        for category,maximum,values in [('WW',20,['18','15','12']),('PT',50,['45','35',None]),('QA',50,['40','30',None])]:
            task,_=obtain(GradeAssessment,gradebook=book,title=f'DEMO - {category} assessment',defaults={'category':category,'max_score':maximum,'assessment_date':assessment_day,'due_date':assessment_day})
            for enrollment,value in zip(enrollments,values):
                obtain(GradeScore,assessment=task,enrollment=enrollment,defaults={'raw_score':Decimal(value) if value is not None else None,'recorded_at':now if value is not None else None,'recorded_by':teacher if value is not None else None})
        if new_book or len(created)>before_grades:save_results(book)
        midnight=timezone.make_aware(datetime.combine(today,time.min))
        obtain(AttendanceRecord,student=students[0],attendance_date=today,defaults={'section':section,'time_in':max(midnight,now-timedelta(minutes=90)),'time_out':max(midnight,now-timedelta(minutes=15)),'recorded_by':teacher,'time_out_by':teacher})
        obtain(AttendanceRecord,student=students[1],attendance_date=today,defaults={'section':section,'time_in':max(midnight,now-timedelta(minutes=30)),'recorded_by':teacher})
        requirement,_=obtain(LearningRequirement,title='DEMO - Mathematics Activity',section=section,defaults={'subject':'Mathematics','description':'DEMO walkthrough only. These are fictional learners, not actual school results.','due_date':today+timedelta(days=2),'created_by':teacher})
        for student,status in zip(students,['SUBMITTED','MISSING','PENDING']):
            record,new=obtain(RequirementRecord,requirement=requirement,student=student,defaults={'status':status,'notes':'DEMO walkthrough data entered at the project owner request.','updated_by':actor})
            if new and status!='PENDING':
                RequirementStatusChange.objects.create(record=record,previous_status='PENDING',status=status,notes=record.notes,changed_by=actor)
        if created:
            _log(SimpleNamespace(user=actor),section,message=f'Added {len(created)} clearly labeled DEMO walkthrough records at the project owner request. No real scan, published grade or AI prediction is represented. Existing school records and account credentials retained.')
        self.stdout.write(self.style.SUCCESS(f'DEMO walkthrough ready. Added {len(created)} records; existing demo entries are retained on repeat runs.'))
        self.stdout.write(f'School year: {year.name}; Section: {section.name}; Teacher: {teacher} (id {teacher.pk}); Subject: DEMO-MATH; Period: {period.name}')
        _,rows=grade_rows(book)
        for row in rows:self.stdout.write(f'{row["student"].first_name} DEMO: Initial Grade {row["initial_grade"] if row["ready"] else "Incomplete"}; {row["remarks"]}')
        self.stdout.write(f'Open /grades/{book.pk}/ and /requirements/{requirement.pk}/. No passwords, active school year, existing records or school policy were changed.')
