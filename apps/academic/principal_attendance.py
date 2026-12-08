"""Read-only school-wide attendance monitoring for the Principal."""
import csv
from datetime import timedelta
from urllib.parse import urlencode

from django import forms
from django.contrib.admin.models import LogEntry
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_safe

from .models import AttendanceRecord, ClassSection, GradeLevel, SchoolYear, Student
from .requirement_views import _csv_cell
from .views import _page, authorized_page


class PrincipalAttendanceFilter(forms.Form):
    school_year = forms.ModelChoiceField(queryset=SchoolYear.objects.all(), required=False, empty_label="All school years")
    start_date = forms.DateField(required=False, label="From date")
    end_date = forms.DateField(required=False, label="To date")
    grade = forms.ModelChoiceField(queryset=GradeLevel.objects.all(), required=False, empty_label="All grade levels")
    section = forms.ModelChoiceField(queryset=ClassSection.objects.select_related("grade_level", "school_year"), required=False, empty_label="All sections")
    q = forms.CharField(required=False, max_length=150, label="Student name or LRN")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "select-input" if isinstance(field.widget, forms.Select) else "text-input"
        for name in ["start_date", "end_date"]:
            self.fields[name].widget = forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "text-input", "max": timezone.localdate().isoformat()})
        self.fields["section"].help_text = "Choose a section in the selected school year and grade, or All sections."

    def clean(self):
        data = super().clean()
        start = data.get("start_date") or data.get("end_date") or timezone.localdate()
        end = data.get("end_date") or start
        if start > end:
            self.add_error("end_date", "The end date must be on or after the start date.")
        if start > timezone.localdate() or end > timezone.localdate():
            self.add_error("end_date", "Attendance reports cannot include future dates.")
        if end - start > timedelta(days=365):
            self.add_error("end_date", "Select a period of at most 366 calendar days.")
        data["start_date"], data["end_date"] = start, end
        section = data.get("section")
        if section:
            if data.get("school_year") and section.school_year_id != data["school_year"].pk:
                self.add_error("section", "The section must belong to the selected school year.")
            elif data.get("grade") and section.grade_level_id != data["grade"].pk:
                self.add_error("section", "The section must belong to the selected grade level.")
        return data


def selection(request):
    data = request.GET.copy()
    if "school_year" not in data:
        year = SchoolYear.objects.filter(is_active=True).first()
        data["school_year"] = str(year.pk) if year else ""
    if not data.get("start_date"):
        data["start_date"] = data.get("end_date") or timezone.localdate().isoformat()
    if not data.get("end_date"):
        data["end_date"] = data["start_date"]
    form = PrincipalAttendanceFilter(data)
    valid = form.is_valid()
    return form, valid


def scoped_queries(data):
    records = AttendanceRecord.objects.select_related("student", "section__grade_level", "section__school_year", "recorded_by", "time_out_by").filter(attendance_date__range=[data["start_date"], data["end_date"]])
    roster = Student.objects.filter(status=Student.Status.ACTIVE, section__isnull=False).select_related("section__grade_level", "section__school_year")
    for field, lookup in [("school_year", "section__school_year"), ("grade", "section__grade_level"), ("section", "section")]:
        if data.get(field):
            records = records.filter(**{lookup: data[field]})
            roster = roster.filter(**{lookup: data[field]})
    for token in data.get("q", "").split():
        records = records.filter(Q(student__first_name__icontains=token) | Q(student__middle_name__icontains=token) | Q(student__last_name__icontains=token) | Q(student__lrn__icontains=token))
        roster = roster.filter(Q(first_name__icontains=token) | Q(middle_name__icontains=token) | Q(last_name__icontains=token) | Q(lrn__icontains=token))
    return records, roster


def row(record=None, student=None):
    return {"record": record, "student": record.student if record else student,
            "section": record.section if record else student.section,
            "status": "Completed" if record and record.time_out else "Time-in recorded" if record else "Not recorded"}


def daily_rows(records, unrecorded):
    rows = [row(record=record) for record in records]
    rows.extend(row(student=student) for student in unrecorded)
    rows.sort(key=lambda item: (item["student"].last_name.casefold(), item["student"].first_name.casefold(), item["student"].lrn))
    return rows


def context_for(request):
    form, valid = selection(request)
    query = {name: form.data.get(name, "") for name in form.fields}
    filter_query = urlencode(query)
    page_query = urlencode({**query, "page": request.GET.get("page", "1")})
    context = {"filter_form": form, "selection_valid": valid, "filter_query": filter_query, "page_query": page_query,
               "server_now": timezone.now().isoformat(), "record_page": Paginator([], 30).get_page(1),
               "active_count": 0, "time_in_count": 0, "time_out_count": 0, "fourth_count": 0, "single_day": True}
    if not valid:
        return context
    data = form.cleaned_data
    records, roster = scoped_queries(data)
    single_day = data["start_date"] == data["end_date"]
    counts = records.aggregate(time_in_count=Count("pk"), time_out_count=Count("pk", filter=Q(time_out__isnull=False)), students=Count("student", distinct=True))
    unrecorded = roster.exclude(pk__in=records.order_by().values("student_id"))
    if single_day:
        page = Paginator(daily_rows(records, unrecorded), 30).get_page(request.GET.get("page"))
    else:
        page = Paginator(records.order_by("-attendance_date", "student__last_name", "student__first_name", "pk"), 30).get_page(request.GET.get("page"))
        page.object_list = [row(record=record) for record in page.object_list]
    context.update(record_page=page, active_count=roster.count(), single_day=single_day,
                   start_date=data["start_date"], end_date=data["end_date"],
                   time_in_count=counts["time_in_count"], time_out_count=counts["time_out_count"],
                   fourth_count=unrecorded.count() if single_day else counts["students"])
    return context


@authorized_page("principal_administration")
@require_safe
def principal_attendance(request):
    return _page(request, "principal_attendance", "attendance", "Attendance Monitoring",
                 "Review saved Teacher attendance across school classes.", **context_for(request))


@authorized_page("principal_administration")
@require_safe
def principal_attendance_live(request):
    context = context_for(request)
    if not context["selection_valid"]:
        return JsonResponse({"error": "Correct the report filters before refreshing."}, status=400)
    return JsonResponse({"server_now": context["server_now"], "html": render_to_string("eduguard/includes/principal_attendance_records.html", context, request=request)})


@authorized_page("principal_administration")
@require_safe
def principal_attendance_export(request):
    form, valid = selection(request)
    if not valid:
        return HttpResponse("Correct the report filters before exporting.", status=400)
    data = form.cleaned_data
    records, roster = scoped_queries(data)
    rows = daily_rows(records, roster.exclude(pk__in=records.order_by().values("student_id"))) if data["start_date"] == data["end_date"] else (row(record=record) for record in records.order_by("-attendance_date", "student__last_name", "student__first_name", "pk").iterator())
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="principal-attendance-{data["start_date"]}-{data["end_date"]}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["Date (Philippine time)", "School year", "Grade", "Section", "LRN", "Student", "Time-in (Philippine time)", "Time-out (Philippine time)", "Time-in recorded by", "Time-out recorded by", "Recording status"])
    for item in rows:
        record, student, section = item["record"], item["student"], item["section"]
        writer.writerow([_csv_cell(value) for value in [record.attendance_date if record else data["start_date"], section.school_year.name, section.grade_level.name, section.name,
            student.lrn, f"{student.last_name}, {student.first_name}",
            timezone.localtime(record.time_in).isoformat() if record else "",
            timezone.localtime(record.time_out).isoformat() if record and record.time_out else "",
            str(record.recorded_by) if record else "", str(record.time_out_by) if record and record.time_out_by else "", item["status"]]])
    return response


@authorized_page("principal_administration")
@require_safe
def principal_attendance_history(request, pk):
    record = get_object_or_404(AttendanceRecord.objects.select_related("student", "section__school_year", "section__grade_level", "recorded_by", "time_out_by"), pk=pk)
    entries = LogEntry.objects.filter(content_type__app_label=AttendanceRecord._meta.app_label, content_type__model=AttendanceRecord._meta.model_name, object_id=str(record.pk)).select_related("user").order_by("-action_time", "-pk")
    return _page(request, "principal_attendance_history", "attendance", "Attendance Scan History",
                 "Recorded scan actions and prior values retained in the audit log.", record=record,
                 history_page=Paginator(entries, 30).get_page(request.GET.get("page")))
