"""Teacher-only daily QR attendance. All recording times come from the server."""
import csv
import io
import json
from functools import wraps

import qrcode
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from .attendance_forms import AttendanceFilterForm, AttendanceScanForm
from .material_forms import available_material_sections
from .models import AttendanceRecord, Student, StudentAttendanceQR
from .requirement_views import _csv_cell
from .school_admin_views import _log
from .views import _page, authorized_page, user_role


def teacher_only(view):
    @authorized_page("attendance")
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if user_role(request.user) != "teacher":
            return HttpResponseForbidden("QR attendance recording is currently available to Teachers only.")
        return view(request, *args, **kwargs)
    return wrapped


def filter_context(request):
    data = request.GET.copy()
    if not data.get("section"):
        first = available_material_sections(request.user).first()
        if first:
            data["section"] = str(first.pk)
    if not data.get("date"):
        data["date"] = timezone.localdate().isoformat()
    form = AttendanceFilterForm(data, user=request.user)
    valid = form.is_valid()
    return form, form.cleaned_data.get("section") if valid else None, form.cleaned_data.get("date") if valid else None


def roster_rows(section, day):
    if not section or not day:
        return []
    records = {record.student_id: record for record in AttendanceRecord.objects.filter(section=section, attendance_date=day)}
    students = Student.objects.filter(Q(pk__in=records) | Q(section=section, status=Student.Status.ACTIVE)).order_by("last_name", "first_name", "pk")
    return [{"student": student, "record": records.get(student.pk)} for student in students]


def attendance_context(request):
    form, section, day = filter_context(request)
    rows = roster_rows(section, day)
    recorded = sum(bool(row["record"]) for row in rows)
    completed = sum(bool(row["record"] and row["record"].time_out) for row in rows)
    return dict(filter_form=form, selected_section=section, attendance_date=day,
                server_now=timezone.now().isoformat(),
                can_scan=False,
                record_page=Paginator(rows, 30).get_page(request.GET.get("page")),
                roster_count=len(rows), recorded_count=recorded, completed_count=completed,
                unrecorded_count=len(rows) - recorded)


@teacher_only
@require_safe
def teacher_attendance(request):
    return _page(request, "teacher_attendance", "attendance", "QR Attendance",
                 "Scan student QR cards to record daily time-in and time-out.", **attendance_context(request))


@teacher_only
@require_safe
def attendance_live(request):
    context = attendance_context(request)
    if not context["filter_form"].is_valid() or not context["selected_section"]:
        return JsonResponse({"error": "This class is unavailable. Reload and check your class assignment."}, status=403)
    return JsonResponse({
        "server_now": context["server_now"], "can_scan": context["can_scan"],
        "records_html": render_to_string("eduguard/includes/attendance_records.html", context, request=request),
    })


@teacher_only
@require_safe
def attendance_export(request):
    form, section, day = filter_context(request)
    if not form.is_valid() or not section:
        return HttpResponse("Choose an accessible section and a valid date.", status=400)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="attendance-{section.pk}-{day.isoformat()}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["Date", "Section", "LRN", "Student", "Time-in (Philippine time)", "Time-out (Philippine time)", "Recording status"])
    for row in roster_rows(section, day):
        student, record = row["student"], row["record"]
        writer.writerow([_csv_cell(value) for value in [day, str(section), student.lrn,
            f"{student.last_name}, {student.first_name}",
            timezone.localtime(record.time_in).isoformat() if record else "",
            timezone.localtime(record.time_out).isoformat() if record and record.time_out else "",
            "Completed" if record and record.time_out else "Time-in recorded" if record else "Not recorded"]])
    return response


@teacher_only
@require_POST
def attendance_scan(request):
    # Compatibility URL: all new movements use the permission-checked gate flow.
    from .gate_views import scan
    return scan(request)


def legacy_attendance_scan(request):
    """Historical implementation retained for audit/regression, not routed."""
    if request.content_type != "application/json" or len(request.body) > 4096:
        return JsonResponse({"error": "Send a valid QR scan request."}, status=400)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "The scan request could not be read."}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({"error": "The scan request could not be read."}, status=400)
    form = AttendanceScanForm(data, user=request.user)
    if not form.is_valid():
        return JsonResponse({"error": "Use an EduGuard student QR card, an assigned section, and a valid scan mode."}, status=400)
    with transaction.atomic():
        credential = StudentAttendanceQR.objects.filter(token=form.cleaned_data["qr"].split(":", 1)[1]).first()
        if not credential:
            return JsonResponse({"error": "QR card unavailable or student not active in this assigned class."}, status=404)
        student = get_object_or_404(Student.objects.select_for_update(), pk=credential.student_id)
        section_id = form.cleaned_data["section"].pk
        if student.status != Student.Status.ACTIVE or student.section_id != section_id or not available_material_sections(request.user).filter(pk=section_id).exists():
            return JsonResponse({"error": "QR card unavailable or student not active in this assigned class."}, status=404)
        now = timezone.now()
        day = timezone.localdate(now)
        if form.cleaned_data["date"] != day:
            return JsonResponse({"error": "Only today's attendance can be recorded. Reload the page if the Philippine calendar date has changed."}, status=409)
        record = AttendanceRecord.objects.filter(student=student, attendance_date=day).first()
        if record and record.section_id != section_id:
            return JsonResponse({"error": "A record already exists under a different section today. Contact the school administrator."}, status=409)
        action = form.cleaned_data["action"]
        updated = bool(record) if action == "time_in" else bool(record and record.time_out)
        reopened = bool(action == "time_in" and record and record.time_out)
        if action == "time_in" and not record:
            record = AttendanceRecord.objects.create(student=student, section_id=section_id, attendance_date=day,
                                                       time_in=now, recorded_by=request.user)
            _log(request, record, created=True, message="Recorded student QR time-in.")
        elif action == "time_in":
            latest = record.time_out or record.time_in
            if now < latest:
                return JsonResponse({"error": "Server time is earlier than the last recorded attendance. Contact technical support."}, status=409)
            previous_in = timezone.localtime(record.time_in).isoformat()
            previous_out = timezone.localtime(record.time_out).isoformat() if record.time_out else "not recorded"
            record.time_in = now
            record.recorded_by = request.user
            record.time_out = None
            record.time_out_by = None
            record.save(update_fields=["time_in", "recorded_by", "time_out", "time_out_by"])
            _log(request, record, message=f"Updated QR time-in to {timezone.localtime(now).isoformat()}. Previous time-in: {previous_in}; previous time-out: {previous_out}." + (" Reopened daily attendance for a new arrival; awaiting a new time-out." if reopened else ""))
        elif action == "time_out" and not record:
            return JsonResponse({"error": "No time-in is recorded for this student today. Record time-in first."}, status=409)
        elif action == "time_out":
            if now < (record.time_out or record.time_in):
                return JsonResponse({"error": "Server time is earlier than the recorded time-in. Contact technical support."}, status=409)
            previous_out = timezone.localtime(record.time_out).isoformat() if record.time_out else "not recorded"
            record.time_out = now
            record.time_out_by = request.user
            record.save(update_fields=["time_out", "time_out_by"])
            _log(request, record, message=f"Recorded QR time-out at {timezone.localtime(now).isoformat()}. Previous time-out: {previous_out}.")
        recorded_at = record.time_in if action == "time_in" else record.time_out
        try:
            from .sms_services import queue_attendance
            with transaction.atomic():queue_attendance(record,action,recorded_at)
        except Exception:
            import logging
            logging.getLogger(__name__).warning('Attendance %s saved; SMS notification requires review.',record.pk)
        return JsonResponse({"ok": True, "updated": updated, "reopened": reopened, "student": f"{student.first_name} {student.last_name}",
                             "action": action, "recorded_at": timezone.localtime(recorded_at).isoformat(),
                             "scanned_at": timezone.localtime(now).isoformat(),
                             "date": day.isoformat(), "message": "Attendance updated to this scan time." if updated else "Attendance saved."})


def active_students(user):
    return Student.objects.filter(section__in=available_material_sections(user), status=Student.Status.ACTIVE).select_related("section__grade_level", "section__school_year")


@teacher_only
@require_safe
def qr_cards(request):
    form, section, _ = filter_context(request)
    students = active_students(request.user).filter(section=section) if section else Student.objects.none()
    return _page(request, "attendance_qr_cards", "attendance", "Student QR Cards", "Issue a QR card for each active student in your assigned classes.",
                 filter_form=form, selected_section=section,
                 student_page=Paginator(students.select_related("attendance_qr"), 30).get_page(request.GET.get("page")))


@teacher_only
@require_POST
def qr_issue(request, pk):
    with transaction.atomic():
        student = get_object_or_404(Student.objects.select_for_update(), pk=pk)
        if not active_students(request.user).filter(pk=student.pk).exists():
            return HttpResponseForbidden("Only active students in your assigned classes can receive QR cards.")
        credential, created = StudentAttendanceQR.objects.get_or_create(student=student, defaults={"created_by": request.user})
        if created:
            _log(request, credential, created=True, message="Issued a student attendance QR card.")
    messages.success(request, "Student QR card is ready. Print it or download the QR image.")
    return redirect("academic:attendance_qr_card", pk=student.pk)


@teacher_only
@require_safe
def qr_card(request, pk):
    student = get_object_or_404(active_students(request.user), pk=pk)
    get_object_or_404(StudentAttendanceQR, student=student)
    return _page(request, "attendance_qr_card", "attendance", "Student Attendance QR", "Print this card for the student to present to the Teacher.", student=student)


@teacher_only
@require_safe
def qr_image(request, pk):
    student = get_object_or_404(active_students(request.user), pk=pk)
    credential = get_object_or_404(StudentAttendanceQR, student=student)
    image = qrcode.make(f"EDUGUARD-STUDENT:{credential.token}")
    output = io.BytesIO()
    image.save(output, format="PNG")
    response = HttpResponse(output.getvalue(), content_type="image/png")
    response["Content-Disposition"] = f'inline; filename="eduguard-student-{student.pk}-qr.png"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
