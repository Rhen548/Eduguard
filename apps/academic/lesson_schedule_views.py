"""Audited schedule changes; deadline timing always uses the first upload."""
import csv
from urllib.parse import urlencode
from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django import forms
from django.db.models import Q,F
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe

from .lesson_forms import LessonPlanScheduleForm, LessonPlanScheduleEditForm, LessonPlanScheduleCancelForm
from .models import LessonPlanSchedule, LessonPlanScheduleAssignment, LessonPlanScheduleChange
from .models import ClassSection,SchoolYear
from .access import teacher_section_access
from .requirement_views import _csv_cell
from .school_admin_views import _log
from .views import _page, authorized_page, user_role


def visible_schedules(user):
    schedules = LessonPlanSchedule.objects.select_related("section__grade_level", "section__school_year", "created_by")
    if user_role(user) != "admin":
        schedules = schedules.filter(assignments__teacher=user)
    return schedules.distinct()


def schedule_rows(schedule, user):
    assignments = schedule.assignments.select_related("teacher", "submission")
    if user_role(user) != "admin":
        assignments = assignments.filter(teacher=user)
    at = timezone.now()
    rows = []
    for assignment in assignments:
        assignment.schedule = schedule
        plan = getattr(assignment, "submission", None)
        can_submit = (not plan and assignment.is_required and not schedule.is_cancelled
                      and assignment.teacher_id == user.pk and schedule.section.school_year.is_active)
        if can_submit:
            from .material_forms import available_material_sections
            can_submit = available_material_sections(user).filter(pk=schedule.section_id).exists()
        rows.append({"assignment": assignment, "plan": plan, "timing": assignment.timing_status(at), "can_submit": can_submit})
    return rows


class ScheduleReportFilter(forms.Form):
    q=forms.CharField(required=False,max_length=150,label='Search schedule, subject or section')
    school_year=forms.ModelChoiceField(queryset=SchoolYear.objects.all(),required=False,empty_label='All school years')
    timing=forms.ChoiceField(required=False,choices=[('','All schedules'),('Pending','Pending'),('Missing','Missing / overdue'),('On Time','On Time'),('Late','Late'),('Cancelled','Cancelled')])


def filtered_schedules(request):
    form=ScheduleReportFilter(request.GET);schedules=visible_schedules(request.user)
    for field in form.fields.values():field.widget.attrs['class']='select-input' if isinstance(field.widget,forms.Select) else 'text-input'
    if not form.is_valid():return form,schedules.none()
    data=form.cleaned_data
    if data.get('school_year'):schedules=schedules.filter(section__school_year=data['school_year'])
    for token in data.get('q','').split():schedules=schedules.filter(Q(title__icontains=token)|Q(subject__icontains=token)|Q(section__name__icontains=token))
    state=data.get('timing')
    if state=='Cancelled':schedules=schedules.filter(is_cancelled=True)
    elif state:
        match=Q(assignments__is_required=True)
        if user_role(request.user)!='admin':match &= Q(assignments__teacher=request.user)
        if state in ('Pending','Missing'):
            match &= Q(assignments__submission__isnull=True)
            schedules=schedules.filter(deadline__lt=timezone.now()) if state=='Missing' else schedules.filter(deadline__gte=timezone.now())
        elif state=='Late':match &= Q(assignments__submission__submitted_at__gt=F('deadline'))
        else:match &= Q(assignments__submission__submitted_at__lte=F('deadline'))
        schedules=schedules.filter(match,is_cancelled=False)
    return form,schedules.distinct()


@authorized_page("lesson_plans")
@require_safe
def schedule_list(request):
    form,schedules=filtered_schedules(request)
    page = Paginator(schedules, 20).get_page(request.GET.get("page"))
    query=urlencode({key:request.GET.get(key,'') for key in form.fields})
    return _page(request, "lesson_schedules", "lesson_plans", "Lesson Plan Schedules",
                 "Submission deadlines set by your school administrator.", schedule_page=page,report_filter=form,filter_query=query)


@authorized_page('lesson_plans')
@require_safe
def schedule_report_export(request):
    form,schedules=filtered_schedules(request)
    if not form.is_valid():return HttpResponse('Correct the report filters before exporting.',status=400)
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="lesson-plan-monitoring.csv"';response.write('\ufeff')
    writer=csv.writer(response);writer.writerow(['Schedule','School year','Section','Subject','Coverage','Deadline (PHT)','Teacher','Timing','First upload (PHT)','Latest upload (PHT)','Version','Review status','Review comments'])
    for schedule in schedules:
        for row in schedule_rows(schedule,request.user):
            if form.cleaned_data.get('timing') not in ('','Cancelled') and row['timing']!=form.cleaned_data['timing']:continue
            plan=row['plan']
            values=[schedule.title,schedule.section.school_year.name,schedule.section.name,schedule.subject,schedule.coverage,timezone.localtime(schedule.deadline).isoformat(),row['assignment'].teacher,row['timing'],timezone.localtime(plan.submitted_at).isoformat() if plan else '',timezone.localtime(plan.last_submitted_at or plan.submitted_at).isoformat() if plan else '',plan.revision_number if plan else '',plan.get_status_display() if plan else 'Not submitted',plan.review_comments if plan else '']
            writer.writerow([_csv_cell(value) for value in values])
    return response


@authorized_page("lesson_plans")
@require_http_methods(["GET", "POST"])
def schedule_create(request):
    if user_role(request.user) != "admin":
        return HttpResponseForbidden("Only administrators can create submission schedules.")
    form = LessonPlanScheduleForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if form.cleaned_data["deadline"] <= timezone.now():
                form.add_error("deadline", "The deadline has already passed. Set a future date and time before publishing.")
            else:
                schedule = form.save(commit=False)
                schedule.created_by = request.user
                schedule.save()
                LessonPlanScheduleAssignment.objects.bulk_create([
                    LessonPlanScheduleAssignment(schedule=schedule, teacher=teacher)
                    for teacher in form.cleaned_data["teachers"]
                ])
                _log(request, schedule, created=True, message="Published lesson-plan schedule with deadline and assigned teachers.")
        if not form.errors:
            messages.success(request, "Submission schedule published.")
            return redirect("academic:lesson_schedule_detail", pk=schedule.pk)
    return schedule_form_page(request, form)


def schedule_form_page(request, form, schedule=None):
    teacher_sections = {
        str(teacher.pk): list(ClassSection.objects.filter(school_year__is_active=True)
                             .filter(teacher_section_access(teacher)).values_list("pk", flat=True).distinct())
        for teacher in form.fields["teachers"].queryset
    }
    if schedule:
        for teacher_id in form.existing_teacher_ids:
            sections = teacher_sections.setdefault(str(teacher_id), [])
            if form.original_section_id not in sections:
                sections.append(form.original_section_id)
    return _page(request, "lesson_schedule_form", "lesson_plans", "Edit Submission Schedule" if schedule else "Create Submission Schedule",
                 "Set a deadline and select the teachers required to submit." if not schedule else "Record your changes and the reason.", form=form,
                 schedule=schedule, editing=bool(schedule),
                 teacher_sections=teacher_sections,
                 sample_deadline=timezone.localtime() + timedelta(days=1))


def schedule_snapshot(schedule):
    return {
        "title": schedule.title, "section": str(schedule.section), "section_id": schedule.section_id,
        "subject": schedule.subject, "coverage": schedule.coverage,
        "deadline": timezone.localtime(schedule.deadline).isoformat(), "cancelled": schedule.is_cancelled,
        "teachers": [{"id": item.teacher_id, "name": str(item.teacher)}
                     for item in schedule.assignments.filter(is_required=True).select_related("teacher").order_by("teacher_id")],
    }


@authorized_page("lesson_plans")
@require_http_methods(["GET", "POST"])
def schedule_edit(request, pk):
    if user_role(request.user) != "admin":
        return HttpResponseForbidden("Only administrators can edit submission schedules.")
    with transaction.atomic():
        schedules = LessonPlanSchedule.objects.select_for_update() if request.method == "POST" else LessonPlanSchedule.objects.all()
        schedule = get_object_or_404(schedules, pk=pk)
        if schedule.is_cancelled:
            messages.info(request, "Cancelled schedules cannot be edited. Create a new schedule if needed.")
            return redirect("academic:lesson_schedule_detail", pk=pk)
        before = schedule_snapshot(schedule)
        form = LessonPlanScheduleEditForm(request.POST if request.method == "POST" else None, instance=schedule)
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["version"] != schedule.version:
                form.add_error(None, "This schedule changed after you opened it. Reload the page before editing.")
            else:
                selected = {teacher.pk for teacher in form.cleaned_data["teachers"]}
                candidate = form.save(commit=False)
                # Compare before writing to avoid duplicate audit entries on a no-op save.
                unchanged = all(before[key] == getattr(candidate, key) for key in ("title", "subject", "coverage"))
                unchanged = unchanged and before["section_id"] == candidate.section_id and before["deadline"] == timezone.localtime(candidate.deadline).isoformat()
                unchanged = unchanged and selected == {item["id"] for item in before["teachers"]}
                if unchanged:
                    messages.info(request, "No changes to save.")
                    return redirect("academic:lesson_schedule_detail", pk=pk)
                candidate.version += 1
                candidate.save()
                candidate.assignments.exclude(teacher_id__in=selected).update(is_required=False)
                for teacher_id in selected:
                    LessonPlanScheduleAssignment.objects.update_or_create(schedule=candidate, teacher_id=teacher_id, defaults={"is_required": True})
                LessonPlanScheduleChange.objects.create(schedule=candidate, action="EDIT", reason=form.cleaned_data["reason"],
                                                        before=before, after=schedule_snapshot(candidate), changed_by=request.user)
                _log(request, candidate, message="Edited lesson-plan schedule. Reason: " + form.cleaned_data["reason"])
                messages.success(request, "Schedule updated. Timing now follows the updated deadline; previous details are kept in history.")
                return redirect("academic:lesson_schedule_detail", pk=pk)
    return schedule_form_page(request, form, schedule)


@authorized_page("lesson_plans")
@require_http_methods(["GET", "POST"])
def schedule_cancel(request, pk):
    if user_role(request.user) != "admin":
        return HttpResponseForbidden("Only administrators can cancel submission schedules.")
    with transaction.atomic():
        schedules = LessonPlanSchedule.objects.select_for_update() if request.method == "POST" else LessonPlanSchedule.objects.all()
        schedule = get_object_or_404(schedules, pk=pk)
        if schedule.is_cancelled:
            messages.info(request, "This schedule has already been cancelled.")
            return redirect("academic:lesson_schedule_detail", pk=pk)
        form = LessonPlanScheduleCancelForm(request.POST if request.method == "POST" else None, initial={"version": schedule.version})
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["version"] != schedule.version:
                form.add_error(None, "This schedule changed after you opened it. Reload and review the current details before cancelling.")
            else:
                before = schedule_snapshot(schedule)
                schedule.is_cancelled = True
                schedule.cancelled_at = timezone.now()
                schedule.cancelled_by = request.user
                schedule.cancellation_reason = form.cleaned_data["reason"]
                schedule.version += 1
                schedule.save(update_fields=["is_cancelled", "cancelled_at", "cancelled_by", "cancellation_reason", "version"])
                LessonPlanScheduleChange.objects.create(schedule=schedule, action="CANCEL", reason=form.cleaned_data["reason"],
                                                        before=before, after=schedule_snapshot(schedule), changed_by=request.user)
                _log(request, schedule, message="Cancelled lesson-plan schedule. Reason: " + form.cleaned_data["reason"])
                messages.success(request, "Schedule cancelled. Existing submissions, downloads, and review history are retained.")
                return redirect("academic:lesson_schedule_detail", pk=pk)
    return _page(request, "lesson_schedule_cancel", "lesson_plans", "Cancel Submission Schedule",
                 "Review the schedule and record why it is being cancelled.", schedule=schedule, form=form)


@authorized_page("lesson_plans")
@require_safe
def schedule_detail(request, pk):
    schedule = get_object_or_404(visible_schedules(request.user), pk=pk)
    rows = schedule_rows(schedule, request.user)
    counts = [(label, sum(row["timing"] == label for row in rows)) for label in ("Pending", "On Time", "Late", "Missing")]
    changes = schedule.changes.select_related("changed_by")
    if user_role(request.user) != "admin":
        changes = changes.none()
    return _page(request, "lesson_schedule_detail", "lesson_plans", schedule.title,
                 "Deadline tracking and document review are recorded separately.", schedule=schedule, rows=rows, counts=counts,
                 change_page=Paginator(changes, 20).get_page(request.GET.get("changes_page")))


@authorized_page("lesson_plans")
@require_safe
def schedule_export(request, pk):
    schedule = get_object_or_404(visible_schedules(request.user), pk=pk)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="lesson-schedule-{schedule.pk}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["Schedule", "Subject", "Section", "Coverage", "Deadline", "Teacher", "Timing", "First submission", "Review status", "Schedule status", "Cancellation reason"])
    for row in schedule_rows(schedule, request.user):
        plan = row["plan"]
        writer.writerow([_csv_cell(value) for value in [
            schedule.title, schedule.subject, schedule.section, schedule.coverage,
            timezone.localtime(schedule.deadline).isoformat(), row["assignment"].teacher,
            row["timing"], timezone.localtime(plan.submitted_at).isoformat() if plan else "",
            plan.get_status_display() if plan else "",
            "Cancelled" if schedule.is_cancelled else "Active", schedule.cancellation_reason,
        ]])
    return response
