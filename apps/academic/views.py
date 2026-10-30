
from datetime import date
from functools import wraps

from django.contrib.auth import (
    authenticate,
    login as auth_login,
    logout as auth_logout,
)
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .models import GradeLevel, SchoolYear, Student
from .sample_data import (
    ATTENDANCE,
    GRADEBOOK,
    INTERVENTIONS,
    LESSON_PLANS,
    REQUIREMENTS,
    STUDENTS,
    WARNINGS,
)


ROLE_INFO = {
    "admin": {
        "name": "Administrator",
        "initials": "AD",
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
    "dashboard": {"admin", "teacher", "guidance"},
    "students": {"admin", "teacher", "guidance"},
    "attendance": {"admin", "teacher"},
    "grades": {"admin", "teacher"},
    "lesson_plans": {"admin", "teacher"},
    "requirements": {"admin", "teacher"},
    "early_warning": {"admin", "teacher", "guidance"},
    "interventions": {"admin", "guidance"},
    "reports": {"admin", "teacher", "guidance"},
}


def user_role(user):
    if user.is_superuser:
        return "admin"

    return str(user.role).lower()


def authorized_page(page):
    def decorator(view):
        @login_required(login_url="prototype:login")
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if user_role(request.user) not in PAGE_ROLES[page]:
                return HttpResponseForbidden(
                    "You do not have permission to access this page."
                )

            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def _page(request, template, active, title, subtitle, **extra):
    role = user_role(request.user)

    info = ROLE_INFO[role].copy()

    info["label"] = (
        request.user.get_full_name()
        or request.user.username
    )

    context = {
        "role": role,
        "role_info": info,
        "active": active,
        "page_title": title,
        "page_subtitle": subtitle,
        "today": date.today(),
        "demo": True,
        **extra,
    }

    return render(
        request,
        f"eduguard/{template}.html",
        context,
    )


def landing(request):
    return render(
        request,
        "eduguard/landing.html",
    )


def login(request):
    if request.user.is_authenticated:
        return redirect("prototype:dashboard")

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

            if user is not None and user.is_active:
                auth_login(request, user)

                request.session.set_expiry(
                    1209600 if remember_me else 0
                )

                return redirect(
                    "prototype:dashboard"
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
def logout(request):
    auth_logout(request)

    return redirect(
        "prototype:login"
    )


def forgot_password(request):
    return render(
        request,
        "eduguard/forgot_password.html",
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
    "teacher": {
        "title": "Teacher Dashboard",
        "subtitle": (
            "A classroom-focused preview of "
            "learning activities and student progress."
        ),
        "metrics": [
            {
                "label": "Sample Student Profiles",
                "value": str(len(STUDENTS)),
                "detail": "Example records, not assigned students",
                "icon": "i-users",
                "color": "color-indigo",
            },
            {
                "label": "Learning Requirements",
                "value": str(len(REQUIREMENTS)),
                "detail": "Sample activities being tracked",
                "icon": "i-file",
                "color": "color-teal",
            },
            {
                "label": "Missing Lesson Plans",
                "value": str(
                    sum(
                        plan["status"] == "Missing"
                        for plan in LESSON_PLANS
                    )
                ),
                "detail": "Across example plan records",
                "icon": "i-clipboard",
                "color": "color-purple",
            },
            {
                "label": "Students to Review",
                "value": str(len(WARNINGS)),
                "detail": "Based on fictional warning examples",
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
    screen = DASHBOARD_CONFIG[
        user_role(request.user)
    ]

    return _page(
        request,
        "dashboard",
        "dashboard",
        screen["title"],
        screen["subtitle"],
        dashboard_metrics=screen["metrics"],
        alerts=WARNINGS[:4],
        students=STUDENTS[:5],
        present_count=9,
        late_count=2,
        absent_count=3,
    )


@authorized_page("students")
def students(request):
    role = user_role(request.user)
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

    if role == "teacher":
        students = students.filter(section__adviser=request.user)

    students = students.order_by("last_name", "first_name", "id")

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
def attendance(request):
    return _page(
        request,
        "attendance",
        "attendance",
        "QR Attendance",
        (
            "Track student time-in, time-out, "
            "and attendance summaries."
        ),
        records=ATTENDANCE,
    )


@authorized_page("grades")
def grades(request):
    return _page(
        request,
        "grades",
        "grades",
        "Grade Management",
        (
            "View class performance and "
            "gradebook summaries."
        ),
        grades=GRADEBOOK,
    )


@authorized_page("lesson_plans")
def lesson_plans(request):
    return _page(
        request,
        "lesson_plans",
        "lesson_plans",
        "Lesson Plan Monitoring",
        (
            "Review teacher submissions and "
            "identify missing lesson plans."
        ),
        plans=LESSON_PLANS,
    )


@authorized_page("requirements")
def requirements(request):
    return _page(
        request,
        "requirements",
        "requirements",
        "Learning Requirements",
        (
            "Track class activities, assignments, "
            "and submission progress."
        ),
        requirements=REQUIREMENTS,
    )


@authorized_page("early_warning")
def early_warning(request):
    return _page(
        request,
        "early_warning",
        "early_warning",
        "Early Warning Insights",
        (
            "Identify concerns and review "
            "transparent sample indicators."
        ),
        warnings=WARNINGS,
    )


@authorized_page("interventions")
def interventions(request):
    return _page(
        request,
        "interventions",
        "interventions",
        "Intervention Management",
        (
            "Manage follow-ups and support "
            "actions for students."
        ),
        interventions=INTERVENTIONS,
    )


@authorized_page("reports")
def reports(request):
    return _page(
        request,
        "reports",
        "reports",
        "Reports & Analytics",
        (
            "Explore report previews "
            "and export sample data."
        ),
    )
