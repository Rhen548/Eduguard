import csv

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods, require_safe

from .models import LearningRequirement, RequirementRecord, RequirementStatusChange, Student
from .requirement_forms import LearningRequirementForm, RequirementStatusForm
from .views import _page, authorized_page, user_role
from .access import teacher_section_access
from .material_forms import available_material_sections


def visible_requirements(user):
    requirements = LearningRequirement.objects.select_related(
        "section__grade_level", "section__school_year", "created_by",
    )
    if user_role(user) == "teacher":
        requirements = requirements.filter(section__school_year__is_active=True).filter(
            teacher_section_access(user, "section__")
        ).distinct()
    return requirements


def editable_requirements(user):
    requirements = visible_requirements(user)
    if user_role(user) == "admin":
        return requirements
    if user_role(user) == "teacher":
        return requirements.filter(created_by=user)
    return requirements.none()


def requirement_counts(records):
    return records.aggregate(
        total_count=Count("pk"),
        submitted_count=Count("pk", filter=Q(status=RequirementRecord.Status.SUBMITTED)),
        pending_count=Count("pk", filter=Q(status=RequirementRecord.Status.PENDING)),
        missing_count=Count("pk", filter=Q(status=RequirementRecord.Status.MISSING)),
    )


@authorized_page("requirements")
@require_safe
def requirement_list(request):
    requirements = visible_requirements(request.user)
    counts = requirement_counts(RequirementRecord.objects.filter(requirement__in=requirements))
    search = request.GET.get("q", "").strip()[:200]
    missing_only = request.GET.get("missing") == "1"
    if search:
        requirements = requirements.filter(Q(title__icontains=search) | Q(subject__icontains=search))
    if missing_only:
        requirements = requirements.filter(records__status=RequirementRecord.Status.MISSING).distinct()
    # Counts always refer to the full roster, even when filtering by missing.
    requirements = LearningRequirement.objects.filter(pk__in=requirements.values("pk")).select_related(
        "section__grade_level", "section__school_year", "created_by",
    ).annotate(
        total_count=Count("records"),
        submitted_count=Count("records", filter=Q(records__status=RequirementRecord.Status.SUBMITTED)),
        missing_count=Count("records", filter=Q(records__status=RequirementRecord.Status.MISSING)),
        pending_count=Count("records", filter=Q(records__status=RequirementRecord.Status.PENDING)),
    ).order_by("-created_at", "-pk")
    return _page(
        request, "requirements", "requirements", "Learning Requirements",
        "Track teacher-recorded student submission statuses.",
        requirement_page=Paginator(requirements, 20).get_page(request.GET.get("page")),
        search=search, missing_only=missing_only,
        can_create=user_role(request.user) in {"admin", "teacher"}, **counts,
    )


@authorized_page("requirements")
@require_http_methods(["GET", "POST"])
def requirement_create(request):
    if user_role(request.user) == "guidance":
        return HttpResponseForbidden("Guidance access to requirements is read-only.")
    form = LearningRequirementForm(
        request.POST if request.method == "POST" else None, user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            # Snapshot active students; later transfers do not rewrite history.
            accessible = available_material_sections(request.user).filter(pk=form.cleaned_data["section"].pk).exists()
            students = list(Student.objects.filter(section=form.cleaned_data["section"], status=Student.Status.ACTIVE)) if accessible else []
            if not accessible:
                form.add_error("section", "Your class access changed. Reload and check your assignment before creating a requirement.")
            elif not students:
                form.add_error("section", "This section has no active students. Add student assignments before creating a requirement.")
            else:
                requirement = form.save(commit=False)
                requirement.created_by = request.user
                requirement.save()
                RequirementRecord.objects.bulk_create([
                    RequirementRecord(requirement=requirement, student=student) for student in students
                ])
                messages.success(request, "Requirement created. All roster statuses start as Pending.")
                return redirect("academic:requirement_detail", pk=requirement.pk)
    return _page(request, "requirement_form", "requirements", "Create Requirement",
                 "Set up a requirement and its student roster.", form=form)


@authorized_page("requirements")
@require_http_methods(["GET", "POST"])
def requirement_edit(request, pk):
    if user_role(request.user) == "guidance":
        return HttpResponseForbidden("Guidance access to requirements is read-only.")
    with transaction.atomic():
        requirements = editable_requirements(request.user)
        if request.method == "POST":
            requirements = requirements.select_for_update()
        requirement = get_object_or_404(requirements, pk=pk)
        form = LearningRequirementForm(request.POST if request.method == "POST" else None, user=request.user, instance=requirement)
        if request.method == "POST" and form.is_valid():
            if not editable_requirements(request.user).filter(pk=pk).exists():
                form.add_error(None, "Your class access changed. Reload and check your assignment before saving.")
            else:
                requirement.save(update_fields=["title", "subject", "description", "due_date", "updated_at"])
                messages.success(request, "Requirement details updated.")
                return redirect("academic:requirement_detail", pk=pk)
    return _page(request, "requirement_form", "requirements", "Edit Requirement",
                 "Update requirement details; the section and roster remain unchanged.",
                 form=form, requirement=requirement)


@authorized_page("requirements")
@require_safe
def requirement_detail(request, pk):
    requirement = get_object_or_404(visible_requirements(request.user), pk=pk)
    records = requirement.records.select_related("student", "updated_by")
    counts = requirement_counts(records)
    selected_status = request.GET.get("status", "")
    if selected_status in RequirementRecord.Status.values:
        records = records.filter(status=selected_status)
    else:
        selected_status = ""
    return _page(
        request, "requirement_detail", "requirements", requirement.title,
        f"{requirement.subject} · {requirement.section}", requirement=requirement,
        record_page=Paginator(records, 50).get_page(request.GET.get("page")),
        can_edit=editable_requirements(request.user).filter(pk=pk).exists(),
        status_choices=RequirementRecord.Status.choices, selected_status=selected_status, **counts,
    )


@authorized_page("requirements")
@require_http_methods(["GET", "POST"])
def requirement_status(request, pk, record_pk):
    if user_role(request.user) == "guidance":
        return HttpResponseForbidden("Guidance access to requirements is read-only.")
    with transaction.atomic():
        requirement = get_object_or_404(editable_requirements(request.user), pk=pk)
        records = requirement.records.select_for_update() if request.method == "POST" else requirement.records.all()
        record = get_object_or_404(records, pk=record_pk)
        previous_status, previous_notes = record.status, record.notes
        form = RequirementStatusForm(
            request.POST if request.method == "POST" else None, instance=record,
        )
        if request.method == "POST" and form.is_valid() and not editable_requirements(request.user).filter(pk=pk).exists():
            form.add_error(None, "Your class access changed. Reload and check your assignment before saving.")
        if request.method == "POST" and form.is_valid():
            record = form.save(commit=False)
            if record.status != previous_status or record.notes != previous_notes:
                record.updated_by = request.user
                record.save(update_fields=["status", "notes", "updated_by", "updated_at"])
                RequirementStatusChange.objects.create(
                    record=record, previous_status=previous_status, status=record.status,
                    notes=record.notes, changed_by=request.user,
                )
            messages.success(request, "Student requirement status saved.")
            return redirect("academic:requirement_detail", pk=pk)
    return _page(
        request, "requirement_status_form", "requirements", "Update Submission Status",
        f"{record.student} · {requirement.title}", form=form, requirement=requirement, record=record,
    )


@authorized_page("requirements")
@require_safe
def requirement_history(request, pk, record_pk):
    requirement = get_object_or_404(visible_requirements(request.user), pk=pk)
    record = get_object_or_404(requirement.records.select_related("student"), pk=record_pk)
    return _page(
        request, "requirement_history", "requirements", "Submission Status History",
        f"{record.student} · {requirement.title}", requirement=requirement, record=record,
        history_page=Paginator(record.history.select_related("changed_by"), 30).get_page(request.GET.get("page")),
    )


def _csv_cell(value):
    text = str(value)
    # Quoting alone does not prevent spreadsheet formula execution.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")) else text


@authorized_page("requirements")
@require_safe
def requirement_export(request, pk):
    requirement = get_object_or_404(visible_requirements(request.user), pk=pk)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="eduguard-requirement-{pk}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["Requirement", "Subject", "Section", "School year", "Due date", "LRN", "Student", "Status", "Notes", "Last updated by", "Last updated"])
    for record in requirement.records.select_related("student", "updated_by").iterator():
        writer.writerow([_csv_cell(value) for value in [
            requirement.title, requirement.subject, requirement.section.name,
            requirement.section.school_year.name, requirement.due_date,
            record.student.lrn, f"{record.student.last_name}, {record.student.first_name}",
            record.get_status_display(), record.notes, record.updated_by or "",
            record.updated_at.isoformat() if record.updated_by_id else "",
        ]])
    return response
