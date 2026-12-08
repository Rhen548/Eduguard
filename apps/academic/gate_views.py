"""Gate-only workflows. No grade, subject-attendance or ML writes."""
import json
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .attendance_forms import AttendanceScanForm
from .gate_services import is_gate_operator, kindergarten_sections, queue_gate_email
from .grade_views import styled
from .models import GateAttendance, GateOperator, Student, StudentAttendanceQR, StudentGuardianContact
from .school_admin_views import _log
from .views import _page, authorized_page, user_role


class GateFilter(forms.Form):
    section = forms.ModelChoiceField(queryset=None, required=False, empty_label='Choose a Kindergarten section')
    date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['section'].queryset = kindergarten_sections()

    def clean_date(self):
        day = self.cleaned_data['date']
        if day > timezone.localdate():
            raise forms.ValidationError('Choose today or a previous date.')
        return day


class GateScan(AttendanceScanForm):
    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields['section'].queryset = kindergarten_sections()


def gate_access(view):
    @authorized_page('attendance')
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if user_role(request.user) != 'admin' and not is_gate_operator(request.user):
            return HttpResponseForbidden('A Principal-authorized gate operator is required.')
        return view(request, *args, **kwargs)
    return wrapped


def gate_context(request):
    data = request.GET.copy()
    if not data.get('section'):
        section = kindergarten_sections().first()
        if section:
            data['section'] = str(section.pk)
    if not data.get('date'):
        data['date'] = timezone.localdate().isoformat()
    form = GateFilter(data)
    valid = form.is_valid()
    section = form.cleaned_data.get('section') if valid else None
    day = form.cleaned_data.get('date') if valid else None
    records = GateAttendance.objects.filter(section=section, attendance_date=day).select_related('student', 'recorded_by', 'time_out_by').prefetch_related('emails') if section else GateAttendance.objects.none()
    return dict(filter_form=styled(form), selected_section=section, attendance_date=day,
                server_now=timezone.now().isoformat(), can_scan=bool(section and day == timezone.localdate() and is_gate_operator(request.user)),
                gate_mode=True, record_page=Paginator(records, 30).get_page(request.GET.get('page')))


@gate_access
@require_safe
def dashboard(request):
    return _page(request, 'gate_attendance', 'gate_attendance', 'Gate Attendance',
                 'Kindergarten school entry and exit. Classroom attendance is recorded separately.', **gate_context(request))


@gate_access
@require_safe
def live(request):
    context = gate_context(request)
    if not context['filter_form'].is_valid() or not context['selected_section']:
        return JsonResponse({'error': 'Choose an active Kindergarten section and valid date.'}, status=400)
    return JsonResponse({'server_now': context['server_now'], 'can_scan': context['can_scan'],
                         'records_html': render_to_string('eduguard/includes/gate_records.html', context, request=request)})


@gate_access
@require_POST
def scan(request):
    if not is_gate_operator(request.user):
        return JsonResponse({'error': 'Only a designated Teacher gate operator can scan.'}, status=403)
    if request.content_type != 'application/json' or len(request.body) > 4096:
        return JsonResponse({'error': 'Send a valid QR scan request.'}, status=400)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'error': 'Invalid scan request.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'Invalid scan request.'}, status=400)
    form = GateScan(data, user=request.user)
    if not form.is_valid():
        return JsonResponse({'error': 'Use an EduGuard QR, an active Kindergarten section, and a valid scan mode.'}, status=400)
    with transaction.atomic():
        # Revocation and recording serialize on the same assignment row.
        operator = GateOperator.objects.select_for_update().filter(teacher=request.user, is_active=True).first()
        if not operator:
            return JsonResponse({'error': 'Gate permission has been revoked.'}, status=403)
        student_id = StudentAttendanceQR.objects.filter(token=form.cleaned_data['qr'].split(':', 1)[1]).values_list('student_id', flat=True).first()
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        section = form.cleaned_data['section']
        if student.status != 'ACTIVE' or student.section_id != section.pk or not kindergarten_sections().filter(pk=section.pk).exists():
            return JsonResponse({'error': 'The QR does not belong to an active student in this Kindergarten section.'}, status=404)
        now = timezone.now()
        day = timezone.localdate(now)
        if form.cleaned_data['date'] != day:
            return JsonResponse({'error': "Only today's gate movements can be recorded."}, status=409)
        record = GateAttendance.objects.filter(student=student, attendance_date=day).first()
        if record and record.section_id != section.pk:
            return JsonResponse({'error': 'A gate record exists under another section today. Ask the Principal to review.'}, status=409)
        kind = form.cleaned_data['action']
        duplicate = bool(record) if kind == 'time_in' else bool(record and record.time_out)
        if kind == 'time_in' and not record:
            record = GateAttendance.objects.create(student=student, section=section, attendance_date=day, time_in=now, recorded_by=request.user)
        elif kind == 'time_out' and not record:
            return JsonResponse({'error': 'Record gate time-in before time-out.'}, status=409)
        elif kind == 'time_out' and not duplicate:
            if now < record.time_in:
                return JsonResponse({'error': 'Server time is earlier than time-in. Contact ICT.'}, status=409)
            record.time_out, record.time_out_by = now, request.user
            record.save(update_fields=['time_out', 'time_out_by'])
        if not duplicate:
            _log(request, record, created=kind == 'time_in', message='Recorded Kindergarten gate ' + kind + '.')
            queue_gate_email(record, kind)
        stamp = record.time_in if kind == 'time_in' else record.time_out
    email = record.emails.filter(kind=kind).first()
    return JsonResponse({'ok': True, 'updated': False, 'duplicate': duplicate,
                         'student': f'{student.first_name} {student.last_name}', 'recorded_at': timezone.localtime(stamp).isoformat(),
                         'email_status': email.get_status_display() if email else 'Not queued', 'action': kind})


class OperatorForm(forms.Form):
    teacher = forms.ModelChoiceField(queryset=get_user_model().objects.none())
    is_active = forms.BooleanField(required=False, initial=True, label='Gate-scanning permission enabled')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['teacher'].queryset = get_user_model().objects.filter(role='TEACHER', is_active=True, is_superuser=False)


@authorized_page('principal_administration')
@require_http_methods(['GET', 'POST'])
def operators(request):
    form = OperatorForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            operator, created = GateOperator.objects.update_or_create(teacher=form.cleaned_data['teacher'], defaults={'is_active': form.cleaned_data['is_active'], 'assigned_by': request.user})
            _log(request, operator, created=created, message='Gate operator permission ' + ('enabled.' if operator.is_active else 'revoked.'))
        messages.success(request, 'Gate operator permission saved.')
        return redirect('academic:gate_operators')
    return _page(request, 'gate_operators', 'gate_attendance', 'Gate Operators', 'Only the Principal authorizes Kindergarten gate-scanning access.',
                 form=styled(form), operators=GateOperator.objects.select_related('teacher', 'assigned_by'))


@authorized_page('principal_administration')
@require_POST
def revoke(request, pk):
    with transaction.atomic():
        operator = get_object_or_404(GateOperator.objects.select_for_update(), pk=pk)
        operator.is_active = False
        operator.assigned_by = request.user
        operator.save(update_fields=['is_active', 'assigned_by', 'updated_at'])
        _log(request, operator, message='Revoked gate-scanning permission.')
    messages.success(request, 'Gate-scanning permission revoked.')
    return redirect('academic:gate_operators')


class GateContactForm(forms.ModelForm):
    class Meta:
        model = StudentGuardianContact
        fields = ['guardian_name', 'email', 'email_consent']
        labels = {'email_consent': 'Guardian authorized gate entry/exit emails to this address'}

    def clean(self):
        data = super().clean()
        if data.get('email_consent') and not data.get('email'):
            self.add_error('email', 'Enter the authorized guardian email address.')
        return data


@authorized_page('principal_administration')
@require_http_methods(['GET', 'POST'])
def contact(request, pk):
    student = get_object_or_404(Student, pk=pk, section__in=kindergarten_sections())
    instance = StudentGuardianContact.objects.filter(student=student).first()
    form = GateContactForm(request.POST if request.method == 'POST' else None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            value = form.save(commit=False)
            value.student, value.updated_by = student, request.user
            value.save()
            _log(request, value, message='Updated guardian gate email authorization.')
        messages.success(request, 'Guardian gate email and consent saved. SMS settings were kept.')
        return redirect('academic:gate_contacts')
    return _page(request, 'gate_contact', 'gate_attendance', 'Guardian Gate Email', 'Record the parent or guardian-authorized email address.', student=student, form=styled(form))


@authorized_page('principal_administration')
@require_safe
def contacts(request):
    students = Student.objects.filter(section__in=kindergarten_sections(), status='ACTIVE').select_related('guardian_contact', 'section__grade_level', 'section__school_year')
    return _page(request, 'gate_contacts', 'gate_attendance', 'Kindergarten Guardian Emails', 'One authorized recipient per student for gate notifications.', student_page=Paginator(students, 30).get_page(request.GET.get('page')))
