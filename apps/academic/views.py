
from functools import wraps

from django.contrib.auth import (
    authenticate,
    login as auth_login,
    logout as auth_logout,
)
from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from django.utils import timezone
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST, require_safe

from .models import GradeLevel, SchoolYear, Student, LessonPlan
from .access import teacher_section_access
from .sample_data import (
    ATTENDANCE,
    INTERVENTIONS,
    STUDENTS,
    WARNINGS,
)


ROLE_INFO = {
    "admin": {
        "name": "Principal / Super Admin",
        "initials": "AD",
    },
    "ict": {
        "name": "ICT Coordinator / System Admin",
        "initials": "ICT",
    },
    "teacher": {
        "name": "Teacher",
        "initials": "TC",
    },
    "guidance": {
        "name": "Guidance Staff",
        "initials": "GS",
    },
}


PAGE_ROLES = {
    "dashboard": {"admin", "ict", "teacher", "guidance"},
    "students": {"admin", "ict", "teacher", "guidance"},
    "attendance": {"admin", "teacher", "guidance"},
    "grades": {"admin", "teacher"},
    "lesson_plans": {"admin", "teacher"},
    "requirements": {"admin", "teacher", "guidance"},
    "learning_materials": {"admin", "teacher"},
    "early_warning": {"admin", "teacher", "guidance"},
    "interventions": {"admin", "teacher", "guidance"},
    "reports": {"admin", "ict", "teacher", "guidance"},
    "administration": {"admin", "ict"},
    "principal_administration": {"admin"},
}


def user_role(user):
    if user.is_superuser:
        return "admin"

    return str(user.role).lower()


def authorized_page(page):
    def decorator(view):
        @never_cache
        @login_required(login_url="academic:login")
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if user_role(request.user) not in ROLE_INFO or user_role(request.user) not in PAGE_ROLES[page]:
                return HttpResponseForbidden(
                    "You do not have permission to access this page."
                )

            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def _page(request, template, active, title, subtitle, **extra):
    role = user_role(request.user)
    from .gate_services import is_gate_operator

    info = ROLE_INFO[role].copy()

    info["label"] = (
        request.user.get_full_name()
        or request.user.username
    )

    context = {
        "role": role,
        "can_operate_gate": role == 'teacher' and is_gate_operator(request.user),
        "is_admin_workspace": role in {"admin", "ict"},
        "advanced_admin_active": role == "admin" and active in {"admin_advanced", "administration", "admin_accounts", "admin_security"},
        "role_info": info,
        "active": active,
        "page_title": title,
        "page_subtitle": subtitle,
        "today": timezone.localdate(),
        **extra,
    }

    return render(
        request,
        f"eduguard/{template}.html",
        context,
    )


@never_cache
def login(request):
    if request.user.is_authenticated:
        if user_role(request.user) not in ROLE_INFO:
            return HttpResponseForbidden("Your account role is not authorized.")
        return redirect("academic:dashboard")

    context = {
        "username": "",
        "remember_me": False,
    }

    if request.method == "POST":
        username = request.POST.get(
            "username", ""
        ).strip()

        password = request.POST.get(
            "password", ""
        )

        remember_me = (
            request.POST.get("remember_me") == "on"
        )

        context.update(
            username=username,
            remember_me=remember_me,
        )

        if not username or not password:
            context["login_error"] = (
                "Enter your username and password."
            )
        else:
            user = authenticate(
                request,
                username=username,
                password=password,
            )

            if user is not None and user.is_active and user_role(user) in ROLE_INFO:
                auth_login(request, user)

                request.session.set_expiry(
                    28800 if remember_me else 0
                )

                return redirect(
                    "academic:dashboard"
                )

            context["login_error"] = (
                "Invalid username or password."
            )

    return render(
        request,
        "eduguard/login.html",
        context,
    )


@require_POST
@never_cache
def logout(request):
    auth_logout(request)

    return redirect(
        "academic:login"
    )


DASHBOARD_CONFIG = {
    "admin": {
        "title": "Overview Dashboard",
        "subtitle": (
            "A school-wide preview of academic "
            "and attendance operations."
        ),
        "metrics": [
            {
                "label": "Active Students",
                "value": "1,248",
                "detail": "Illustrative school-wide total",
                "icon": "i-users",
                "color": "color-indigo",
            },
            {
                "label": "Attendance Rate",
                "value": "94.6%",
                "detail": "Illustrative school-wide rate",
                "icon": "i-scan",
                "color": "color-teal",
            },
            {
                "label": "Academic Average",
                "value": "85.3",
                "detail": "Illustrative school-wide average",
                "icon": "i-book",
                "color": "color-purple",
            },
            {
                "label": "Students at Risk",
                "value": "28",
                "detail": "Illustrative school-wide count",
                "icon": "i-alert",
                "color": "color-amber",
            },
        ],
    },
    "guidance": {
        "title": "Guidance Dashboard",
        "subtitle": (
            "Focus on student concerns, "
            "interventions, and follow-up activity."
        ),
        "metrics": [
            {
                "label": "Students Flagged",
                "value": str(len(WARNINGS)),
                "detail": "Fictional early-warning list",
                "icon": "i-users",
                "color": "color-indigo",
            },
            {
                "label": "High-Risk Cases",
                "value": str(
                    sum(
                        warning["risk"] == "High"
                        for warning in WARNINGS
                    )
                ),
                "detail": "For human review only",
                "icon": "i-alert",
                "color": "color-amber",
            },
            {
                "label": "Pending Follow-ups",
                "value": str(
                    sum(
                        case["status"] == "To Do"
                        for case in INTERVENTIONS
                    )
                ),
                "detail": "Example intervention records",
                "icon": "i-clock",
                "color": "color-purple",
            },
            {
                "label": "Resolved Cases",
                "value": str(
                    sum(
                        case["status"] == "Resolved"
                        for case in INTERVENTIONS
                    )
                ),
                "detail": "Example intervention records",
                "icon": "i-check",
                "color": "color-teal",
            },
        ],
    },
}


@authorized_page("dashboard")
def dashboard(request):
    if user_role(request.user) in {"admin", "ict"}:
        from .school_admin_views import admin_overview
        return admin_overview(request)
    if user_role(request.user) == "teacher":
        from .teacher_views import teacher_dashboard
        return teacher_dashboard(request)
    if user_role(request.user) == 'guidance':
        from .intervention_services import visible_cases
        from .models import RequirementRecord
        cases=visible_cases(request.user)
        metrics=[
            {'label':'Assigned for review','value':str(cases.filter(status='OPEN').count()),'detail':'Saved academic referrals assigned to you'},
            {'label':'Support in progress','value':str(cases.filter(status='IN_PROGRESS').count()),'detail':'Recorded academic support cases'},
            {'label':'Missing Requirement Records','value':str(RequirementRecord.objects.filter(status='MISSING').count()),'detail':'Teacher-recorded missing submissions; not AI predictions'},
            {'label':'Resolved cases','value':str(cases.filter(status='RESOLVED').count()),'detail':'Saved reviewed resolutions'},
        ]
        return _page(request,'guidance_dashboard_live','dashboard','Guidance Dashboard','Your assigned academic referrals and follow-ups.',
            cases=cases,dashboard_metrics=metrics,open_count=metrics[0]['value'],progress_count=metrics[1]['value'],
            resolved_count=metrics[3]['value'],missing_requirements=metrics[2]['value'])
    from .models import RequirementRecord
    screen = DASHBOARD_CONFIG[
        user_role(request.user)
    ]
    metrics = [metric.copy() for metric in screen["metrics"]]
    if user_role(request.user) == "guidance":
        metrics[2].update(
            label="Missing Requirement Records",
            value=str(RequirementRecord.objects.filter(status=RequirementRecord.Status.MISSING).count()),
            detail="Teacher-recorded missing submissions; not AI predictions",
        )

    return _page(
        request,
        "dashboard",
        "dashboard",
        screen["title"],
        screen["subtitle"],
        dashboard_metrics=metrics,
        alerts=WARNINGS[:4],
        students=STUDENTS[:5],
        present_count=9,
        late_count=2,
        absent_count=3,
    )


def visible_students(user):
    """Current-year students, restricted to advisory sections for teachers."""
    active_year = SchoolYear.objects.filter(is_active=True).first()

    students = Student.objects.select_related(
        "section",
        "section__grade_level",
        "section__school_year",
        "section__adviser",
    )

    if active_year:
        students = students.filter(section__school_year=active_year)
    else:
        students = students.none()

    if user_role(user) == "teacher":
        students = students.filter(teacher_section_access(user, "section__")).distinct()

    students = students.order_by("last_name", "first_name", "id")
    return active_year, students


@authorized_page("students")
@require_safe
def students(request):
    if user_role(request.user) in ('admin','ict'):
        from .student_views import directory
        return directory(request)
    active_year, students = visible_students(request.user)

    return _page(
        request,
        "students",
        "students",
        "Student Directory",
        "Browse student records, class details, and academic monitoring information.",
        student_records=students,
        grade_levels=GradeLevel.objects.all(),
        active_school_year=active_year,
        total_students=students.count(),
    )


@authorized_page("attendance")
@require_safe
def attendance(request):
    if user_role(request.user) == "admin":
        from .principal_attendance import principal_attendance
        return principal_attendance(request)
    if user_role(request.user) == "teacher":
        from .attendance_views import teacher_attendance
        return teacher_attendance(request)
    from .guidance_attendance import guidance_attendance
    return guidance_attendance(request)


@authorized_page("grades")
def grades(request):
    from .grade_views import grade_list
    return grade_list(request)


@authorized_page("early_warning")
def early_warning(request):
    from .early_warning.integration_views import overview
    return overview(request)


@authorized_page("interventions")
@require_safe
def interventions(request):
    from .intervention_views import case_list
    return case_list(request)


@authorized_page("reports")
def reports(request):
    if user_role(request.user) in {"admin", "ict"}:
        from .school_admin_views import admin_reports
        return admin_reports(request)
    from .staff_reporting import staff_reports
    return staff_reports(request)
