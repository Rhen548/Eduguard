from pathlib import Path
import csv
from django.core.exceptions import ValidationError

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Count
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods, require_safe

from .lesson_forms import LessonPlanForm, LessonPlanReviewForm, LessonPlanRevisionForm
from .material_forms import available_material_sections
from .models import LessonPlan, LessonPlanVersion, LessonPlanReview, LessonPlanScheduleAssignment, LessonPlanSchedule
from .requirement_views import _csv_cell
from .school_admin_views import _log
from django.utils import timezone
from .views import _page, authorized_page, user_role


def visible_lesson_plans(user):
    plans = LessonPlan.objects.select_related(
        "section__grade_level", "section__school_year", "submitted_by", "reviewed_by",
        "schedule_assignment__schedule",
    )
    # A submitted plan belongs to its author, including after adviser changes
    # or school-year rollover. Other teachers' plans remain private.
    if user_role(user) != "admin":
        plans = plans.filter(submitted_by=user)
    return plans


@authorized_page("lesson_plans")
@require_safe
def lesson_plan_list(request):
    all_plans = visible_lesson_plans(request.user)
    counts = all_plans.aggregate(
        total_submitted=Count("pk"),
        awaiting_count=Count("pk", filter=Q(status=LessonPlan.Status.SUBMITTED)),
        in_review_count=Count("pk", filter=Q(status=LessonPlan.Status.FOR_REVIEW)),
        approved_count=Count("pk", filter=Q(status=LessonPlan.Status.APPROVED)),
        revision_count=Count("pk", filter=Q(status=LessonPlan.Status.NEEDS_REVISION)),
    )
    plans, search, selected_status = filtered_lesson_plans(request)
    page = Paginator(plans, 20).get_page(request.GET.get("page"))
    return _page(
        request, "lesson_plans", "lesson_plans", "Lesson Plan Monitoring",
        "Track submissions, review feedback, and lesson-plan status.",
        plan_page=page, search=search, selected_status=selected_status,
        status_choices=LessonPlan.Status.choices, **counts,
    )


def filtered_lesson_plans(request):
    plans = visible_lesson_plans(request.user)
    search = request.GET.get("q", "").strip()[:200]
    if search:
        plans = plans.filter(
            Q(title__icontains=search) | Q(subject__icontains=search)
            | Q(coverage__icontains=search) | Q(section__name__icontains=search)
            | Q(submitted_by__first_name__icontains=search)
            | Q(submitted_by__last_name__icontains=search)
            | Q(submitted_by__username__icontains=search)
        )
    selected_status = request.GET.get("status", "")
    if selected_status in LessonPlan.Status.values:
        plans = plans.filter(status=selected_status)
    else:
        selected_status = ""
    return plans, search, selected_status


def ensure_current_version(plan):
    """Called only inside write transactions; also supports imported records."""
    return LessonPlanVersion.objects.get_or_create(
        lesson_plan=plan, number=plan.revision_number,
        defaults={"file": plan.file.name, "original_filename": plan.original_filename,
                  "file_size": plan.file_size, "submitted_by": plan.submitted_by,
                  "submitted_at": plan.last_submitted_at or plan.submitted_at},
    )[0]


def unavailable_schedule(request):
    response = _page(request, "lesson_schedule_unavailable", "lesson_plans", "Schedule unavailable for upload",
                     "Open your current submission schedules to continue.")
    response.status_code = 404
    return response


@authorized_page("lesson_plans")
@require_http_methods(["GET", "POST"])
def lesson_plan_upload(request):
    form = LessonPlanForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        user=request.user,
    )
    if request.method == "GET":
        assignment = None
        if "assignment" in request.GET:
            raw = request.GET.get("assignment", "")
            if not raw.isascii() or not raw.isdigit() or len(raw) > 19 or not 0 < int(raw) <= 9223372036854775807:
                return unavailable_schedule(request)
            existing_plan = visible_lesson_plans(request.user).filter(
                schedule_assignment_id=raw, submitted_by=request.user,
            ).first()
            if existing_plan:
                return redirect("academic:lesson_plan_detail", pk=existing_plan.pk)
            try:
                assignment = form.fields["schedule_assignment"].clean(raw)
            except ValidationError:
                return unavailable_schedule(request)
        if assignment:
            schedule = assignment.schedule
            form.initial.update(schedule_assignment=assignment.pk, section=schedule.section_id,
                                subject=schedule.subject, coverage=schedule.coverage, title=schedule.title,
                                schedule_version=schedule.version)
    if request.method == "POST" and form.is_valid():
        plan = form.save(commit=False)
        plan.submitted_by = request.user
        plan.original_filename = Path(form.cleaned_data["file"].name).name
        plan.file_size = form.cleaned_data["file"].size
        plan.last_submitted_at = timezone.now()
        try:
            with transaction.atomic():
                if plan.schedule_assignment_id:
                    schedule = LessonPlanSchedule.objects.select_for_update().get(pk=plan.schedule_assignment.schedule_id)
                    assignment = LessonPlanScheduleAssignment.objects.select_for_update().get(pk=plan.schedule_assignment_id)
                    if (schedule.is_cancelled or not assignment.is_required or
                            schedule.version != form.cleaned_data["schedule_version"]):
                        form.add_error("schedule_assignment", "This schedule changed or was cancelled. Reload the schedule before submitting.")
                    elif LessonPlan.objects.filter(schedule_assignment=assignment).exists():
                        form.add_error("schedule_assignment", "This schedule already has your submission. Open its details instead.")
                    if form.errors:
                        return render_upload_form(request, form)
                # Assignment/year changes must also be checked after form validation.
                if not available_material_sections(request.user).filter(pk=plan.section_id).exists():
                    form.add_error("section", "Your class assignment changed. Reload the page or ask the ICT Coordinator to check your current section access.")
                    return render_upload_form(request, form)
                plan.save()
                ensure_current_version(plan)
        except Exception:
            if plan.file and plan.file._committed:
                plan.file.delete(save=False)
            raise
        messages.success(request, "Lesson plan submitted successfully.")
        return redirect("academic:lesson_plans")
    return render_upload_form(request, form)


def render_upload_form(request, form):
    options = {str(assignment.pk): {
        "version": assignment.schedule.version, "title": assignment.schedule.title,
        "section": assignment.schedule.section_id, "subject": assignment.schedule.subject,
        "coverage": assignment.schedule.coverage,
    } for assignment in form.fields["schedule_assignment"].queryset}
    return _page(
        request, "lesson_plan_form", "lesson_plans", "Submit Lesson Plan",
        "Upload a lesson plan for your class.", form=form, schedule_options=options,
    )


@authorized_page("lesson_plans")
@require_safe
def lesson_plan_download(request, pk):
    plan = get_object_or_404(visible_lesson_plans(request.user), pk=pk)
    try:
        document = plan.file.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404("The document is unavailable. Contact an administrator.")
    response = FileResponse(
        document, as_attachment=True, filename=plan.original_filename,
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


def can_revise_plan(user, plan):
    return (
        plan.submitted_by_id == user.pk and plan.status == LessonPlan.Status.NEEDS_REVISION
        and (not plan.schedule_assignment_id or (plan.schedule_assignment.is_required and not plan.schedule_assignment.schedule.is_cancelled))
        and plan.section.school_year.is_active
        and available_material_sections(user).filter(pk=plan.section_id).exists()
    )


@authorized_page("lesson_plans")
@require_safe
def lesson_plan_detail(request, pk):
    plan = get_object_or_404(visible_lesson_plans(request.user), pk=pk)
    return _page(
        request, "lesson_plan_detail", "lesson_plans", plan.title,
        f"{plan.subject} · {plan.section}", plan=plan,
        can_review=user_role(request.user) == "admin", can_revise=can_revise_plan(request.user, plan),
        version_page=Paginator(plan.versions.select_related("submitted_by"), 10).get_page(request.GET.get("versions_page")),
        review_page=Paginator(plan.reviews.select_related("reviewed_by"), 20).get_page(request.GET.get("reviews_page")),
    )


@authorized_page("lesson_plans")
@require_http_methods(["GET", "POST"])
def lesson_plan_review(request, pk):
    if user_role(request.user) != "admin":
        return HttpResponseForbidden("Only administrators may review or change lesson-plan status.")
    with transaction.atomic():
        plans = LessonPlan.objects.select_for_update() if request.method == "POST" else visible_lesson_plans(request.user)
        plan = get_object_or_404(plans, pk=pk)
        marker = plan.reviews.values_list("pk", flat=True).first() or 0
        form = LessonPlanReviewForm(
            request.POST if request.method == "POST" else None,
            initial={"status": plan.status if plan.status != LessonPlan.Status.SUBMITTED else LessonPlan.Status.FOR_REVIEW,
                     "comments": plan.review_comments, "revision_number": plan.revision_number, "review_marker": marker},
        )
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["revision_number"] != plan.revision_number or form.cleaned_data["review_marker"] != marker:
                form.add_error(None, "This lesson plan changed after you opened it. Reload the page and review the latest version and feedback.")
            elif form.cleaned_data["status"] == LessonPlan.Status.APPROVED and (not plan.file or not plan.file.storage.exists(plan.file.name)):
                form.add_error(None, "The submitted document is unavailable. Restore it before approving this lesson plan.")
            elif plan.status != form.cleaned_data["status"] or plan.review_comments != form.cleaned_data["comments"]:
                ensure_current_version(plan)
                previous_status = plan.status
                plan.status = form.cleaned_data["status"]
                plan.review_comments = form.cleaned_data["comments"]
                plan.reviewed_by = request.user
                plan.reviewed_at = timezone.now()
                plan.save(update_fields=["status", "review_comments", "reviewed_by", "reviewed_at"])
                LessonPlanReview.objects.create(
                    lesson_plan=plan, revision_number=plan.revision_number,
                    previous_status=previous_status, status=plan.status,
                    comments=plan.review_comments, reviewed_by=request.user,
                )
                _log(request, plan, message=f"Updated lesson-plan version {plan.revision_number} status to {plan.get_status_display()}.")
                messages.success(request, "Lesson-plan review saved. The teacher can now see your feedback.")
                return redirect("academic:lesson_plan_detail", pk=pk)
            else:
                messages.info(request, "No changes to save.")
                return redirect("academic:lesson_plan_detail", pk=pk)
    return _page(request, "lesson_plan_review_form", "lesson_plans", "Review Lesson Plan",
                 f"{plan.title} · Version {plan.revision_number}", plan=plan, form=form)


@authorized_page("lesson_plans")
@require_http_methods(["GET", "POST"])
def lesson_plan_revision(request, pk):
    with transaction.atomic():
        if request.method == "POST":
            # Use the same lock order as schedule edits and new uploads.
            existing = get_object_or_404(visible_lesson_plans(request.user), pk=pk, submitted_by=request.user)
            if existing.schedule_assignment_id:
                LessonPlanSchedule.objects.select_for_update().get(pk=existing.schedule_assignment.schedule_id)
        plans = LessonPlan.objects.select_for_update() if request.method == "POST" else visible_lesson_plans(request.user)
        plan = get_object_or_404(plans, pk=pk, submitted_by=request.user)
        if not can_revise_plan(request.user, plan):
            return HttpResponseBadRequest("A revised file requires Needs Revision status, an active class assignment in the active school year, and a schedule that has not been cancelled.")
        marker = plan.reviews.values_list("pk", flat=True).first() or 0
        form = LessonPlanRevisionForm(
            request.POST if request.method == "POST" else None,
            request.FILES if request.method == "POST" else None,
            initial={"revision_number": plan.revision_number, "review_marker": marker},
        )
        if request.method == "POST" and form.is_valid():
            if form.cleaned_data["revision_number"] != plan.revision_number or form.cleaned_data["review_marker"] != marker:
                form.add_error(None, "The document or review feedback changed. Reload this page and check the latest feedback before continuing.")
            else:
                ensure_current_version(plan)
                upload = form.cleaned_data["file"]
                plan.file = upload
                plan.original_filename = Path(upload.name).name
                plan.file_size = upload.size
                plan.revision_number += 1
                plan.last_submitted_at = timezone.now()
                plan.status = LessonPlan.Status.SUBMITTED
                plan.review_comments = ""
                plan.reviewed_by = None
                plan.reviewed_at = None
                try:
                    plan.save(update_fields=["file", "original_filename", "file_size", "revision_number", "last_submitted_at", "status", "review_comments", "reviewed_by", "reviewed_at"])
                    ensure_current_version(plan)
                except Exception:
                    if plan.file and plan.file._committed:
                        plan.file.delete(save=False)
                    raise
                messages.success(request, "Revised lesson plan submitted for a new review. Earlier versions and feedback are retained.")
                return redirect("academic:lesson_plan_detail", pk=pk)
    return _page(request, "lesson_plan_revision_form", "lesson_plans", "Submit Revised Lesson Plan",
                 f"{plan.title} · Current version {plan.revision_number}", plan=plan, form=form)


@authorized_page("lesson_plans")
@require_safe
def lesson_plan_version_download(request, pk, number):
    plan = get_object_or_404(visible_lesson_plans(request.user), pk=pk)
    version = get_object_or_404(plan.versions, number=number)
    try:
        document = version.file.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404("This document version is unavailable. Contact an administrator.")
    response = FileResponse(document, as_attachment=True, filename=version.original_filename, content_type="application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@authorized_page("lesson_plans")
@require_safe
def lesson_plan_export(request):
    plans, _, _ = filtered_lesson_plans(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="eduguard-lesson-plans.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["Title", "Subject", "Section", "School year", "Coverage", "Submitted by", "Original submission", "Latest submission", "Version", "Status", "Last reviewer", "Review updated", "Review comments"])
    for plan in plans.iterator():
        writer.writerow([_csv_cell(value) for value in [
            plan.title, plan.subject, plan.section.name, plan.section.school_year.name,
            plan.coverage, plan.submitted_by, plan.submitted_at.isoformat(),
            (plan.last_submitted_at or plan.submitted_at).isoformat(), plan.revision_number,
            plan.get_status_display(), plan.reviewed_by or "", plan.reviewed_at.isoformat() if plan.reviewed_at else "", plan.review_comments,
        ]])
    return response
