"""Add explicit lesson-plan walkthrough schedules and valid Word example files."""
from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile,ZIP_DEFLATED
from pathlib import Path
from xml.sax.saxutils import escape
from types import SimpleNamespace
from django.core.management.base import BaseCommand,CommandError
from django.core.files.base import ContentFile
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.conf import settings
from django.utils import timezone
from apps.academic.models import ClassSection,LessonPlanSchedule,LessonPlanScheduleAssignment,LessonPlan,LessonPlanVersion
from apps.academic.principal_dashboard import DEMO_SECTION
from apps.academic.school_admin_views import _log


def document(revised=False):
    lines=['DEMO LESSON PLAN - MATHEMATICS','Demonstration document only; not an approved school instructional plan.','Grade 7: Fractions','Objective: explain equivalent fractions.','Activity: compare fraction strips.','Assessment: identify equivalent fractions.']
    if revised:lines+=['Revision: added measurable objective and differentiated practice.','Success criterion: answer at least four of five practice questions correctly.']
    stream=BytesIO()
    with ZipFile(stream,'w',ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+''.join('<w:p><w:r><w:t>'+escape(line)+'</w:t></w:r></w:p>' for line in lines)+'<w:sectPr/></w:body></w:document>')
    return stream.getvalue()


class Command(BaseCommand):
    help='Add labeled DEMO lesson schedules, one reviewable Word submission and two walkthrough Word files. Existing entries are never reset.'

    def handle(self,*args,**options):
        section=ClassSection.objects.filter(name=DEMO_SECTION,school_year__is_active=True).select_related('adviser').first()
        actor=get_user_model().objects.filter(Q(role='ADMIN')|Q(is_superuser=True),is_active=True).order_by('-is_superuser','pk').first()
        if not section or not section.adviser or not actor:raise CommandError('Prepare the existing DEMO class, adviser and Principal first.')
        teacher=section.adviser
        if not teacher.is_active or teacher.role!='TEACHER':raise CommandError('The DEMO adviser must be an active Teacher.')
        stored=[];now=timezone.now()
        try:
            with transaction.atomic():
                schedules=[]
                for title,days in [('DEMO LP - Teacher upload practice',2),('DEMO LP - Principal review practice',2),('DEMO LP - Missing submission example',-2)]:
                    schedule,new=LessonPlanSchedule.objects.get_or_create(title=title,section=section,defaults={'subject':'Mathematics','coverage':'DEMO - Fractions','deadline':now+timedelta(days=days),'created_by':actor})
                    assignment,_=LessonPlanScheduleAssignment.objects.get_or_create(schedule=schedule,teacher=teacher)
                    schedules.append(schedule)
                    if new:_log(SimpleNamespace(user=actor),schedule,created=True,message='Created labeled DEMO lesson-plan walkthrough; historical missing example is not a real staff compliance record.')
                    if title=='DEMO LP - Principal review practice' and not LessonPlan.objects.filter(schedule_assignment=assignment).exists():
                        upload=document()
                        plan=LessonPlan(title='DEMO - Fractions lesson plan',schedule_assignment=assignment,subject='Mathematics',coverage=schedule.coverage,section=section,submitted_by=teacher,original_filename='DEMO-lesson-plan-v1.docx',file_size=len(upload))
                        plan.file.save(plan.original_filename,ContentFile(upload),save=False);stored.append((plan.file.storage,plan.file.name));plan.save()
                        LessonPlanVersion.objects.create(lesson_plan=plan,number=1,file=plan.file.name,original_filename=plan.original_filename,file_size=plan.file_size,submitted_by=teacher,submitted_at=plan.submitted_at)
                        _log(SimpleNamespace(user=actor),plan,created=True,message='Initialized labeled DEMO submission for review practice at project owner request; not an actual Teacher upload.')
        except Exception:
            for storage,name in stored:storage.delete(name)
            raise
        for revised in [False,True]:
            path=Path(settings.BASE_DIR)/'docs'/('DEMO-lesson-plan-v2.docx' if revised else 'DEMO-lesson-plan-v1.docx')
            if not path.exists():path.write_bytes(document(revised))
        self.stdout.write(self.style.SUCCESS(f'DEMO lesson workflow ready for existing Teacher {teacher.username}. Original records, feedback, deadlines and passwords retained.'))
        for schedule in schedules:self.stdout.write(f'{schedule.title}: /lesson-plans/schedules/{schedule.pk}/ | {timezone.localtime(schedule.deadline).isoformat()}')
