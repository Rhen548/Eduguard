import csv
import json

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import school_admin_forms as forms
from .models import (
    ClassSection, GradeLevel, GradingPeriod, LearningMaterial, LearningRequirement,
    LessonPlan, RequirementRecord, SchoolYear, Student, Subject, TeachingAssignment,
)
from .requirement_views import _csv_cell
from .views import _page, authorized_page, user_role


RESOURCES = {
    "school-years": (SchoolYear, forms.SchoolYearForm, "School Years", ["Name", "Start", "End", "Active"], ["name"], [],
                     lambda obj: [obj.name, obj.start_date or "—", obj.end_date or "—", "Yes" if obj.is_active else "No"]),
    "grade-levels": (GradeLevel, forms.GradeLevelForm, "Grade Levels", ["Name", "Order", "Department"], ["name"], [],
                     lambda obj: [obj.name, obj.level_order, obj.get_department_display()]),
    "sections": (ClassSection, forms.SectionForm, "Class Sections", ["Section", "Grade", "School year", "Adviser"], ["name", "school_year__name", "adviser__username"], ["grade_level", "school_year", "adviser"],
                 lambda obj: [obj.name, obj.grade_level, obj.school_year, obj.adviser or "Not assigned"]),
    "students": (Student, forms.StudentForm, "Student Records", ["LRN", "Student", "Section", "Status"], ["lrn", "first_name", "last_name"], ["section__grade_level", "section__school_year"],
                 lambda obj: [obj.lrn, f"{obj.last_name}, {obj.first_name}", obj.section or "Not assigned", obj.get_status_display()]),
    "subjects": (Subject, forms.SubjectForm, "Subjects", ["Name", "Grade Levels", "Active"], ["name", "grade_levels__name"], [],
                 lambda obj: [obj.name, ', '.join(level.name for level in obj.grade_levels.all()) or 'Not configured', "Yes" if obj.is_active else "No"]),
    "teaching-assignments": (TeachingAssignment, forms.TeachingAssignmentForm, "Teacher Assignments", ["Teacher", "Subject", "Section", "Active"], ["teacher__username", "teacher__first_name", "teacher__last_name", "subject__name", "subject__code", "section__name"], ["teacher", "subject", "section__grade_level", "section__school_year"],
                             lambda obj: [obj.teacher, obj.subject, obj.section, "Yes" if obj.is_active else "No"]),
    "grading-periods": (GradingPeriod, forms.GradingPeriodForm, "Grading Periods", ["Grading period", "School year", "Periods per school year", "Period number", "Period start", "Period end"], ["name", "school_year__name"], ["school_year"],
                        lambda obj: [obj.name, obj.school_year, ('3 terms per year' if obj.grading_scheme == 'TERM' else '4 quarters per year') + (' (historical calendar)' if obj.grading_scheme != obj.school_year.grading_scheme else ''), obj.order, obj.start_date or "—", obj.end_date or "—"]),
}

RESOURCE_LABELS = {
    "school-years": "school year", "grade-levels": "grade level", "sections": "class section",
    "students": "student record", "subjects": "subject", "teaching-assignments": "teacher assignment",
    "grading-periods": "grading period",
}

RESOURCE_DESCRIPTIONS = {
    "school-years": "Set school-year dates and choose the active year.",
    "grade-levels": "Organize grade levels, order, and departments.",
    "sections": "Manage class sections and assign their advisers.",
    "students": "Update student profiles, LRNs, and section assignments.",
    "subjects": "Manage subject names, applicable grade levels, and active status.",
    "teaching-assignments": "Connect teachers to their subjects and class sections.",
    "grading-periods": "Set the names, dates, and order of grading periods.",
}


def _config(resource):
    if resource not in RESOURCES:
        raise Http404("School setup page not found.")
    return RESOURCES[resource]


def _resource_queryset(resource, search=""):
    model, _, _, _, search_fields, related, _ = _config(resource)
    queryset = model.objects.select_related(*related) if related else model.objects.all()
    if resource == 'teaching-assignments':
        queryset = queryset.filter(section__in=forms.available_setup_sections())
    if resource == 'grading-periods':
        queryset = queryset.filter(school_year_id__in=SchoolYear.objects.values('pk'))
    if resource == 'subjects':
        queryset = queryset.prefetch_related('grade_levels').distinct()
    if search:
        for token in search.split():
            condition = Q()
            for field in search_fields:
                condition |= Q(**{f"{field}__icontains": token})
            queryset = queryset.filter(condition)
    return queryset.order_by(*(["name", "pk"] if resource == "subjects" else list(model._meta.ordering or []) + ["pk"]))


def _log(request, obj, created=False, message="Updated through EduGuard School Setup."):
    LogEntry.objects.create(
        user=request.user, content_type=ContentType.objects.get_for_model(obj),
        object_id=str(obj.pk), object_repr=str(obj)[:200],
        action_flag=ADDITION if created else CHANGE, change_message=message,
    )


def administrator_activity(user):
    entries = LogEntry.objects.select_related("user").order_by("-action_time", "-pk")
    if user_role(user) == "ict":
        entries = entries.filter(
            Q(content_type__app_label="accounts", content_type__model="user")
            | Q(content_type__app_label="axes", content_type__model="accessattempt")
            | Q(content_type__app_label="academic", content_type__model__in=[
                "schoolyear", "gradelevel", "classsection", "student", "subject", "teachingassignment", "gradingperiod",
            ])
        )
    return entries


def admin_statistics(user=None, technical=False):
    if technical or (user is not None and user_role(user) == "ict"):
        from axes.models import AccessAttempt
        return [
            ("School accounts", get_user_model().objects.count()),
            ("Active teacher accounts", get_user_model().objects.filter(role="TEACHER", is_active=True).count()),
            ("Active guidance accounts", get_user_model().objects.filter(role="GUIDANCE", is_active=True).count()),
            ("Recorded failed-login entries", AccessAttempt.objects.count()),
            ("Class sections", ClassSection.objects.count()),
            ("Active subjects", Subject.objects.filter(is_active=True).count()),
        ]
    return [
        ("Registered students", Student.objects.count()),
        ("Active students in active school year", Student.objects.filter(status="ACTIVE", section__school_year__is_active=True).count()),
        ("Class sections", ClassSection.objects.count()),
        ("Active teacher accounts", get_user_model().objects.filter(role="TEACHER", is_active=True).count()),
        ("Active guidance accounts", get_user_model().objects.filter(role="GUIDANCE", is_active=True).count()),
        ("Active subjects", Subject.objects.filter(is_active=True).count()),
        ("Active teaching assignments in active year", TeachingAssignment.objects.filter(is_active=True, subject__is_active=True, teacher__is_active=True, teacher__role="TEACHER", section__school_year__is_active=True).count()),
        ("Learning materials", LearningMaterial.objects.count()),
        ("Submitted lesson plans", LessonPlan.objects.count()),
        ("Approved lesson plans", LessonPlan.objects.filter(status=LessonPlan.Status.APPROVED).count()),
        ("Lesson plans needing revision", LessonPlan.objects.filter(status=LessonPlan.Status.NEEDS_REVISION).count()),
        ("Learning requirements", LearningRequirement.objects.count()),
        ("Submitted requirement records", RequirementRecord.objects.filter(status="SUBMITTED").count()),
        ("Missing requirement records", RequirementRecord.objects.filter(status="MISSING").count()),
    ]


@authorized_page("administration")
@require_safe
def admin_overview(request):
    principal={}
    template='ict_dashboard'
    recent_activity=administrator_activity(request.user)[:12]
    if user_role(request.user)=='admin':
        from .principal_dashboard import summary_context, dashboard_visual_context
        from .principal_activity import activity_rows
        principal=summary_context(request)
        principal.update(dashboard_visual_context(principal))
        principal['principal_activity_rows']=activity_rows(recent_activity)
        template='principal_dashboard'
    else:
        from .ict_workspace import dashboard_context
        principal=dashboard_context(RESOURCES,recent_activity)
        principal['statistics']=admin_statistics(request.user)
    return _page(
        request, template, "dashboard", "System Administration" if user_role(request.user) == "ict" else "Principal Dashboard",
        "School setup and monitoring from saved records.", statistics=principal.pop('statistics',[]) if principal else admin_statistics(request.user),
        active_years=SchoolYear.objects.filter(is_active=True),
        setup_links=[(key, value[2]) for key, value in RESOURCES.items()],
        setup_cards=[(key, value[2], RESOURCE_DESCRIPTIONS[key]) for key, value in RESOURCES.items()],
        recent_activity=recent_activity,**principal,
    )


@authorized_page("principal_administration")
@require_safe
def advanced_administration(request):
    return _page(
        request, "admin_advanced", "admin_advanced", "Advanced Administration",
        "Technical support and recovery controls for the Principal.",
        setup_cards=[(key, value[2], RESOURCE_DESCRIPTIONS[key]) for key, value in RESOURCES.items()],
    )


@authorized_page("principal_administration")
@require_safe
def advanced_reports(request):
    return admin_reports(request, technical=True)


@authorized_page("administration")
@require_safe
def resource_list(request, resource):
    _, _, title, headers, _, _, cells = _config(resource)
    search = request.GET.get("q", "").strip()[:200]
    page = Paginator(_resource_queryset(resource, search), 30).get_page(request.GET.get("page"))
    period_date_warnings = []
    if resource == 'grading-periods':
        for period in page:
            year = period.school_year
            if (period.start_date and period.end_date and year.start_date and year.end_date
                    and period.start_date == year.start_date and period.end_date == year.end_date):
                period_date_warnings.append(f'{period.name}: the saved dates cover the entire school year. Use Edit to enter the confirmed dates for this grading period only.')
    return _page(
        request, "school_setup_list", "administration", title, "Administrator school setup.",
        resource=resource, headers=headers, record_page=page,
        rows=[(obj, cells(obj)) for obj in page], search=search,
        record_label=RESOURCE_LABELS[resource], column_count=len(headers) + 1,
        invalid_assignment_count=TeachingAssignment.objects.exclude(section__in=forms.available_setup_sections()).count() if resource == 'teaching-assignments' else 0,
        invalid_period_count=GradingPeriod.objects.exclude(school_year_id__in=SchoolYear.objects.values('pk')).count() if resource == 'grading-periods' else 0,
        period_date_warnings=period_date_warnings,
        setup_links=[(key, value[2]) for key, value in RESOURCES.items()],
    )


@authorized_page("administration")
@require_http_methods(["GET", "POST"])
def resource_form(request, resource, pk=None):
    model, form_class, title, _, _, _, _ = _config(resource)
    with transaction.atomic():
        queryset=model.objects.select_for_update() if request.method=='POST' else model.objects.all()
        if resource in {'school-years','grading-periods'} and request.method=='POST':list(SchoolYear.objects.select_for_update().order_by('pk'))
        instance=get_object_or_404(queryset,pk=pk) if pk is not None else None
        if resource == 'teaching-assignments' and request.method == 'POST':
            try:
                list(Subject.objects.select_for_update().filter(pk=request.POST.get('subject')).values_list('pk', flat=True))
            except (ValueError, TypeError, OverflowError):
                pass
        previous=forms.setup_record_values(instance) if instance else None
        form=form_class(request.POST if request.method=='POST' else None,instance=instance)
        if request.method=='POST' and form.is_valid():
            candidate=forms.setup_record_values(form.instance)
            if resource == 'subjects':
                candidate['grade_levels'] = sorted(form.cleaned_data['grade_levels'].values_list('pk', flat=True))
            if instance is not None and candidate==previous:
                messages.info(request,'No changes to save. Existing details and history were kept.')
                return redirect('academic:school_setup',resource=resource)
            try:
                with transaction.atomic():
                    obj=form.save()
                    if resource in {'students','grading-periods'}:
                        from .models import Gradebook
                        from .early_warning.sources import capture_state
                        affected=Gradebook.objects.filter(enrollments__student=obj).distinct() if resource=='students' else Gradebook.objects.filter(period=obj)
                        for book in affected.select_for_update().select_related('period','section__grade_level','policy').order_by('pk'):
                            capture_state(book,actor=request.user,action='student_record_changed' if resource=='students' else 'period_dates_changed')
                    current=forms.setup_record_values(obj)
                    _log(request,obj,created=instance is None,message=json.dumps({'action':'school_setup_changed','resource':resource,'previous':previous,'current':current},ensure_ascii=True))
            except IntegrityError:
                form.add_error(None,'The record conflicts with another saved record. Reload the list and check for duplicates before saving again.')
            else:
                messages.success(request,'Record saved successfully.')
                return redirect('academic:school_setup',resource=resource)
    return _page(
        request, "school_setup_form", "administration", f"{'Edit' if instance else 'Add'} {RESOURCE_LABELS[resource]}",
        "Review the details below, then save your changes.",
        form=form, resource=resource, instance=instance,
    )


@authorized_page("administration")
@require_POST
def activate_school_year(request, pk):
    with transaction.atomic():
        # Lock every existing year to serialize switches between them.
        years = list(SchoolYear.objects.select_for_update().order_by("pk"))
        target = next((year for year in years if year.pk == pk), None)
        if target is None:
            raise Http404("School year not found.")
        SchoolYear.objects.exclude(pk=pk).update(is_active=False)
        SchoolYear.objects.filter(pk=pk).update(is_active=True)
        _log(request, target, message="Activated school year; other school years were deactivated.")
    messages.success(request, "Active school year updated. Teacher class access now follows the selected year.")
    return redirect("academic:school_setup", resource="school-years")


@authorized_page("administration")
@require_safe
def admin_reports(request, technical=False):
    technical = technical or user_role(request.user) == "ict"
    principal={}
    if not technical:
        from .principal_dashboard import summary_context
        principal=summary_context(request)
    return _page(
        request, "admin_reports", "admin_advanced" if technical and user_role(request.user) == "admin" else "reports", "School Setup Reports" if technical else "Principal Reports",
        "Print or export actual saved records.", statistics=principal.pop('statistics',[]) if principal else admin_statistics(request.user, technical=technical),
        technical_reports=technical,
        report_links=[("summary", "System summary")] + [(key, value[2]) for key, value in RESOURCES.items()],**principal,
    )


@authorized_page("administration")
@require_safe
def admin_export(request, resource):
    if resource == "summary":
        if user_role(request.user)=='admin' and request.GET.get('scope')!='setup':
            from .principal_dashboard import summary_context
            summary=summary_context(request)
            if not summary['summary_valid']:return HttpResponse('Correct the summary filters before exporting.',status=400)
            headers,rows=['Metric','Value'],[('Report scope',summary['summary_scope'])]+summary['statistics']
            if summary['demo_sections'].exists():rows.insert(1,('Demonstration data','Includes clearly labeled DEMO records; not official school results.'))
        else:
            headers, rows = ["Metric", "Value"], admin_statistics(request.user, technical=request.GET.get("scope") == "setup")
    else:
        _, _, _, headers, _, _, cells = _config(resource)
        rows = (cells(obj) for obj in _resource_queryset(resource,request.GET.get('q','').strip()[:200]).iterator(chunk_size=200))
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="eduguard-admin-{resource}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_cell(cell) for cell in row])
    return response


@authorized_page('administration')
@require_safe
def assignment_subject_options(request):
    assignment = None
    if request.GET.get('assignment'):
        try:
            assignment = TeachingAssignment.objects.filter(pk=request.GET['assignment']).first()
            if assignment and request.GET.get('teacher') and str(assignment.teacher_id) != request.GET['teacher']:
                assignment = None
        except (ValueError, TypeError, OverflowError):
            pass
    subjects = forms.assignment_subjects(request.GET.get('section'), assignment)
    return JsonResponse({'subjects': [{'id': item.pk, 'label': str(item)} for item in subjects]})
