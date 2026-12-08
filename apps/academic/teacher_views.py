from django.db.models import Count, F, Q
from django.db.models.functions import Coalesce
from django.http import HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.http import require_safe

from .lesson_views import visible_lesson_plans
from .material_forms import available_material_sections
from .models import LessonPlan, LessonPlanScheduleAssignment, Student
from .requirement_views import visible_requirements
from .views import _page, authorized_page, user_role, visible_students


@authorized_page("dashboard")
@require_safe
def teacher_dashboard(request):
    if user_role(request.user) != "teacher":
        return HttpResponseForbidden("This workspace is for Teacher accounts.")
    year, students = visible_students(request.user)
    sections = available_material_sections(request.user)
    sections = sections.filter(school_year=year) if year else sections.none()
    section_ids = set(sections.values_list("pk", flat=True))
    plans = visible_lesson_plans(request.user)
    requirements = visible_requirements(request.user).filter(section_id__in=section_ids)
    statuses = plans.aggregate(
        total=Count("pk"), awaiting=Count("pk", filter=Q(status__in=[LessonPlan.Status.SUBMITTED, LessonPlan.Status.FOR_REVIEW])),
        approved=Count("pk", filter=Q(status=LessonPlan.Status.APPROVED)),
        revision=Count("pk", filter=Q(status=LessonPlan.Status.NEEDS_REVISION)),
    )
    metrics = [
        {"label": "Active Assigned Students", "value": str(students.filter(status=Student.Status.ACTIVE).count()),
         "detail": "Your current-year advisory and teaching sections", "icon": "i-users", "color": "color-indigo"},
        {"label": "Learning Requirements", "value": str(requirements.count()),
         "detail": "Saved requirements in your current assigned classes", "icon": "i-file", "color": "color-teal"},
        {"label": "Submitted Lesson Plans", "value": str(statuses["total"]),
         "detail": "Your saved submissions across all school years", "icon": "i-clipboard", "color": "color-purple"},
        {"label": "Needs Revision", "value": str(statuses["revision"]),
         "detail": "Your submissions with a recorded revision request", "icon": "i-alert", "color": "color-amber"},
    ]
    assignments = LessonPlanScheduleAssignment.objects.filter(
        teacher=request.user, is_required=True, schedule__is_cancelled=False,
        schedule__section__school_year=year,
    ) if year else LessonPlanScheduleAssignment.objects.none()
    now = timezone.now()
    timing = assignments.aggregate(
        pending=Count("pk", filter=Q(submission__isnull=True, schedule__deadline__gte=now)),
        missing=Count("pk", filter=Q(submission__isnull=True, schedule__deadline__lt=now)),
        on_time=Count("pk", filter=Q(submission__submitted_at__lte=F("schedule__deadline"))),
        late=Count("pk", filter=Q(submission__submitted_at__gt=F("schedule__deadline"))),
    )
    due = assignments.filter(submission__isnull=True).select_related(
        "schedule__section__grade_level", "schedule__section__school_year",
    ).order_by("schedule__deadline", "pk")[:5]
    due_rows = [{"assignment": item, "timing": "Missing" if item.schedule.deadline < now else "Pending",
                 "can_submit": item.schedule.section_id in section_ids} for item in due]
    revisions = plans.filter(status=LessonPlan.Status.NEEDS_REVISION)
    revision_rows = [{"plan": plan, "can_revise": plan.section_id in section_ids and (
        not plan.schedule_assignment_id or (plan.schedule_assignment.is_required and not plan.schedule_assignment.schedule.is_cancelled)
    )} for plan in revisions.order_by("-reviewed_at", "-pk")[:5]]
    return _page(
        request, "teacher_dashboard", "dashboard", "Teacher Dashboard",
        "Your assigned classes, submission deadlines, and Principal feedback.",
        active_school_year=year, dashboard_metrics=metrics, plan_counts=statuses,
        timing_counts=[("Pending", timing["pending"]), ("On Time", timing["on_time"]), ("Late", timing["late"]), ("Missing", timing["missing"])],
        due_rows=due_rows, revision_rows=revision_rows,
        recent_plans=plans.annotate(latest_upload_at=Coalesce("last_submitted_at", "submitted_at")).order_by("-latest_upload_at", "-pk")[:5],
        class_count=len(section_ids),
        teaching_sections=sections.select_related("grade_level", "school_year").annotate(
            active_student_count=Count("students", filter=Q(students__status=Student.Status.ACTIVE), distinct=True),
        )[:6],
    )
