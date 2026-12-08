"""Add an unassigned DEMO learner and practice section, preserving existing data."""
import json
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.db.models import Q
from apps.academic.models import ClassSection,Student
from apps.academic.principal_dashboard import DEMO_SECTION
from apps.academic.school_admin_views import _log


class Command(BaseCommand):
    help='Add Part 2 DEMO directory data without transferring existing learners or changing academic records.'

    @transaction.atomic
    def handle(self,*args,**options):
        original=ClassSection.objects.filter(name=DEMO_SECTION,school_year__is_active=True).select_related('grade_level','school_year','adviser').first()
        actor=get_user_model().objects.filter(Q(role='ADMIN')|Q(is_superuser=True),is_active=True).order_by('-is_superuser','pk').first()
        if not original or not actor:raise CommandError('Prepare the Part 1 DEMO class and an active Principal first.')
        section,new_section=ClassSection.objects.get_or_create(name='DEMO - Assignment Practice',grade_level=original.grade_level,school_year=original.school_year,defaults={'adviser':original.adviser})
        student,new_student=Student.objects.get_or_create(lrn='999999980004',defaults={'first_name':'Dario','last_name':'DEMO Learner','status':'ACTIVE','section':None})
        if not student.last_name.startswith('DEMO '):raise CommandError('The reserved demo LRN is already in use by a non-demo learner. No records were changed.')
        for obj,new,resource in [(section,new_section,'sections'),(student,new_student,'students')]:
            if new:
                current={field.attname:str(getattr(obj,field.attname)) for field in obj._meta.concrete_fields}
                _log(SimpleNamespace(user=actor),obj,created=True,message=json.dumps({'action':'school_setup_changed','resource':resource,'previous':None,'current':current,'note':'DEMO Part 2 walkthrough data; not actual enrollment processing.'}))
        self.stdout.write(self.style.SUCCESS(f'Part 2 DEMO ready: Dario DEMO Learner ({student.lrn}), Student ID {student.pk}; current section: {student.section or "Unassigned"}.'))
        self.stdout.write(f'Practice section: {section}. Added {int(new_student)} student and {int(new_section)} section. Existing edits and all academic records retained.')
