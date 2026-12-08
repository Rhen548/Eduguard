from pathlib import Path
import re
from datetime import timedelta

from django import forms
from django.core.exceptions import ValidationError

from .material_forms import available_material_sections, validate_material_file
from .models import LessonPlan
from .models import LessonPlanSchedule, LessonPlanScheduleAssignment, ClassSection
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.db.models import Q
from .access import teacher_section_access


class LessonPlanForm(forms.ModelForm):
    schedule_version = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    schedule_assignment = forms.ModelChoiceField(
        queryset=LessonPlanScheduleAssignment.objects.none(), required=False,
        label="Submission schedule", empty_label="Unscheduled submission",
        help_text="Select your assigned schedule to have this submission counted toward its deadline.",
        widget=forms.Select(attrs={"class": "select-input full-width"}),
    )
    class Meta:
        model = LessonPlan
        fields = ["schedule_assignment", "title", "subject", "section", "coverage", "file"]
        labels = {"coverage": "Week / date range"}
        widgets = {
            "title": forms.TextInput(attrs={"class": "text-input"}),
            "subject": forms.TextInput(attrs={"class": "text-input"}),
            "section": forms.Select(attrs={"class": "select-input full-width"}),
            "coverage": forms.TextInput(attrs={"class": "text-input", "placeholder": "e.g. Week 1 or Nov 9–13, 2026"}),
            "file": forms.FileInput(attrs={"class": "text-input", "accept": ".pdf,.doc,.docx"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].queryset = available_material_sections(user)
        self.fields["schedule_assignment"].queryset = LessonPlanScheduleAssignment.objects.filter(
            teacher=user, submission__isnull=True,
            is_required=True, schedule__is_cancelled=False,
            schedule__section__in=self.fields["section"].queryset,
            schedule__section__school_year__is_active=True,
        ).select_related("schedule__section__grade_level", "schedule__section__school_year")

    def clean(self):
        data = super().clean()
        assignment = data.get("schedule_assignment")
        if assignment:
            schedule = assignment.schedule
            if data.get("schedule_version") != schedule.version:
                self.add_error("schedule_assignment", "This schedule changed or its details are missing. Open the schedule and choose Submit lesson plan again.")
            if data.get("section") != schedule.section:
                self.add_error("section", "Select the class section specified by the schedule.")
            if data.get("subject", "").strip().casefold() != schedule.subject.strip().casefold():
                self.add_error("subject", "Use the subject specified by the schedule.")
            if data.get("coverage", "").strip() != schedule.coverage.strip():
                self.add_error("coverage", "Use the week / date range specified by the schedule.")
        return data

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if Path(upload.name).suffix.lower() not in {".pdf", ".doc", ".docx"}:
            raise ValidationError("Use a PDF or Word (.doc/.docx) document.")
        return validate_material_file(upload)


class TeacherMultipleChoiceField(forms.ModelMultipleChoiceField):
    def _check_values(self, values):
        # Reject oversized forged IDs before constructing an IN query. Some DB
        # drivers raise OverflowError rather than returning an empty queryset.
        for value in values:
            raw = str(value)
            if not raw.isascii() or not raw.isdigit() or len(raw) > 19 or not 0 < int(raw) <= 9223372036854775807:
                raise ValidationError(self.error_messages["invalid_pk_value"], code="invalid_pk_value", params={"pk": value})
        return super()._check_values(values)


class LessonPlanScheduleForm(forms.ModelForm):
    teachers = TeacherMultipleChoiceField(
        queryset=get_user_model().objects.none(),
        help_text="Check the teachers required to submit. Only active advisers or teachers assigned to the selected section can be included.",
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = LessonPlanSchedule
        fields = ["title", "section", "subject", "coverage", "deadline", "teachers"]
        labels = {"coverage": "Week / date range", "deadline": "Deadline (Philippine time)"}
        widgets = {
            "title": forms.TextInput(attrs={"class": "text-input", "placeholder": "e.g. Week 1 - Application Development Lesson Plan"}),
            "subject": forms.TextInput(attrs={"class": "text-input", "placeholder": "e.g. Application Development"}),
            "section": forms.Select(attrs={"class": "select-input full-width"}),
            "coverage": forms.TextInput(attrs={"class": "text-input", "placeholder": "e.g. Week 1"}),
            "deadline": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "text-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_deadline = self.instance.deadline if self.instance.pk else None
        self.original_section_id = self.instance.section_id if self.instance.pk else None
        self.original_subject = self.instance.subject if self.instance.pk else None
        self.existing_teacher_ids = set(self.instance.assignments.filter(is_required=True).values_list("teacher_id", flat=True)) if self.instance.pk else set()
        sections = Q(school_year__is_active=True)
        if self.instance.pk:
            sections |= Q(pk=self.original_section_id)
        self.fields["section"].queryset = ClassSection.objects.filter(sections).select_related("grade_level", "school_year")
        teachers = Q(role="TEACHER", is_active=True) | Q(pk__in=self.existing_teacher_ids)
        self.fields["teachers"].queryset = get_user_model().objects.filter(teachers).order_by("last_name", "first_name", "username")
        if self.instance.pk:
            self.initial["teachers"] = list(self.existing_teacher_ids)
        self.fields["deadline"].help_text = "Enter both a future date and a time. Example: tomorrow at 5:00 PM (17:00), Philippine time. A date alone is incomplete."
        self.fields["deadline"].error_messages["invalid"] = "Enter a complete date and time, for example tomorrow at 5:00 PM."
        now = timezone.now()
        minimum = timezone.localtime(now).replace(second=0, microsecond=0) + timedelta(minutes=1)
        attrs = self.fields["deadline"].widget.attrs
        attrs["min"] = minimum.strftime("%Y-%m-%dT%H:%M")
        attrs["data-server-now"] = str(int(now.timestamp() * 1000))
        if self.original_deadline:
            original = timezone.localtime(self.original_deadline).strftime("%Y-%m-%dT%H:%M")
            attrs["data-original-deadline"] = original
            if self.original_deadline <= now:
                # Existing overdue schedules may retain their recorded deadline.
                attrs["min"] = original
            self.fields["deadline"].help_text += " When editing, you may keep the recorded deadline; any replacement must be in the future."

    def clean_deadline(self):
        value = self.cleaned_data["deadline"]
        raw = self.data.get(self.add_prefix("deadline"), "")
        if isinstance(raw, str) and not re.search(r"[T ]\d{2}:\d{2}", raw):
            raise ValidationError("Enter both the deadline date and time, for example tomorrow at 5:00 PM.")
        if self.original_deadline and value.replace(second=0, microsecond=0) == self.original_deadline.replace(second=0, microsecond=0):
            # datetime-local displays minutes; keep original seconds and timing history.
            return self.original_deadline
        if value <= timezone.now():
            raise ValidationError("Set a future date and time for the deadline (Philippine time).")
        return value

    def clean(self):
        data = super().clean()
        section = data.get("section")
        if section and "teachers" in data:
            invalid = [str(teacher) for teacher in data["teachers"]
                       if not (teacher.pk in self.existing_teacher_ids and section.pk == self.original_section_id)
                       and (not teacher.is_active or teacher.role != "TEACHER"
                            or not section.school_year.is_active
                            or not ClassSection.objects.filter(pk=section.pk).filter(teacher_section_access(teacher)).exists())]
            if invalid:
                self.add_error("teachers", "These teachers are not assigned to the selected section: " + ", ".join(invalid))
        if self.instance.pk and self.instance.assignments.filter(submission__isnull=False).exists():
            if section and section.pk != self.original_section_id:
                self.add_error("section", "The section cannot change after a teacher has submitted.")
            if data.get("subject") is not None and data["subject"] != self.original_subject:
                self.add_error("subject", "The subject cannot change after a teacher has submitted.")
            if "teachers" in data:
                selected = {teacher.pk for teacher in data["teachers"]}
                submitted = set(self.instance.assignments.filter(submission__isnull=False).values_list("teacher_id", flat=True))
                if not submitted.issubset(selected):
                    self.add_error("teachers", "A teacher who has submitted cannot be removed. The submission and history must be retained.")
        return data


class LessonPlanScheduleEditForm(LessonPlanScheduleForm):
    reason = forms.CharField(max_length=2000, label="Reason for change", widget=forms.Textarea(attrs={"class": "text-input", "rows": 3}),
                             help_text="Example: Extended submission deadline.")
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["version"] = self.instance.version


class LessonPlanScheduleCancelForm(forms.Form):
    reason = forms.CharField(max_length=2000, label="Reason for cancellation", widget=forms.Textarea(attrs={"class": "text-input", "rows": 4}),
                             help_text="Example: Duplicate schedule; use the updated Week 1 schedule.")
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class LessonPlanReviewForm(forms.Form):
    status = forms.ChoiceField(
        choices=[choice for choice in LessonPlan.Status.choices if choice[0] != LessonPlan.Status.SUBMITTED],
        widget=forms.Select(attrs={"class": "select-input full-width"}),
    )
    comments = forms.CharField(
        max_length=2000, required=False, label="Review comments",
        help_text="Explain the changes needed when selecting Needs Revision.",
        widget=forms.Textarea(attrs={"class": "text-input", "rows": 5}),
    )
    revision_number = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    review_marker = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        if data.get("status") == LessonPlan.Status.NEEDS_REVISION and not data.get("comments"):
            self.add_error("comments", "Describe the changes the teacher needs to make.")
        return data


class LessonPlanRevisionForm(forms.Form):
    file = forms.FileField(
        label="Revised lesson plan", widget=forms.FileInput(attrs={"class": "text-input", "accept": ".pdf,.doc,.docx"}),
        help_text="PDF or Word, up to 10 MB. Earlier versions will be retained.",
    )
    revision_number = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    review_marker = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if Path(upload.name).suffix.lower() not in {".pdf", ".doc", ".docx"}:
            raise ValidationError("Use a PDF or Word (.doc/.docx) document.")
        return validate_material_file(upload)
