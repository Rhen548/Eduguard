from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from django.core import signing
import hashlib
import json
from uuid import uuid4

from .models import ClassSection, GradeLevel, GradingPeriod, SchoolYear, Student, Subject, TeachingAssignment, GradeAssessment, AttendanceRecord


def setup_record_values(instance):
    values = {field.attname: str(getattr(instance, field.attname)) for field in instance._meta.concrete_fields}
    if isinstance(instance, Subject):
        values['grade_levels'] = sorted(instance.grade_levels.values_list('pk', flat=True)) if instance.pk else []
    return values


def setup_snapshot(instance):
    values=setup_record_values(instance)
    return hashlib.sha256(json.dumps(values,sort_keys=True,default=str).encode()).hexdigest()


class StyledModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.snapshot=setup_snapshot(self.instance) if self.instance.pk else None
        if self.snapshot:
            token=signing.dumps({'model':self.instance._meta.label_lower,'pk':self.instance.pk,'snapshot':self.snapshot},salt='school-setup-edit')
            self.fields['edit_version']=forms.CharField(initial=token,widget=forms.HiddenInput,max_length=2048)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                continue
            field.widget.attrs["class"] = "select-input full-width" if isinstance(field.widget, forms.Select) else "text-input"
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(attrs={"class": "text-input", "type": "date"}, format="%Y-%m-%d")

    def clean(self):
        data=super().clean()
        if self.snapshot:
            try:token=signing.loads(data.get('edit_version',''),salt='school-setup-edit')
            except (signing.BadSignature,ValueError,TypeError):token={}
            if token!={'model':self.instance._meta.label_lower,'pk':self.instance.pk,'snapshot':self.snapshot}:
                self.add_error(None,'This record changed or its edit version is missing. Reload and review the latest details before saving.')
        return data


class SchoolYearForm(StyledModelForm):
    class Meta:
        model = SchoolYear
        fields = ["name", "start_date", "end_date", "grading_scheme"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['grading_scheme'].required=False
        self.fields['grading_scheme'].label='Grading period system'
        self.fields['grading_scheme'].help_text='Choose three terms for the DepEd SY 2026–2027 calendar. Existing periods and gradebooks keep their original calendar type.'

    def clean_grading_scheme(self):
        return self.cleaned_data.get('grading_scheme') or self.instance.grading_scheme or 'QUARTER'

    def clean(self):
        data = super().clean()
        if self.instance.pk:
            for period in self.instance.grading_periods.all():
                for date in (period.start_date, period.end_date):
                    if date and ((data.get("start_date") and date < data["start_date"]) or (data.get("end_date") and date > data["end_date"])):
                        raise forms.ValidationError("These dates would exclude an existing grading period. Update its dates first.")
            for field,lookup in [('start_date','lt'),('end_date','gt')]:
                value=data.get(field)
                if value and (GradeAssessment.objects.filter(gradebook__section__school_year=self.instance).filter(Q(**{f'assessment_date__{lookup}':value})|Q(**{f'due_date__{lookup}':value})).exists() or AttendanceRecord.objects.filter(section__school_year=self.instance,**{f'attendance_date__{lookup}':value}).exists()):
                    self.add_error(field,'These dates would exclude saved grade or attendance records. Keep their school-year history intact.')
        return data


class GradeLevelForm(StyledModelForm):
    class Meta:
        model = GradeLevel
        fields = ["name", "level_order", "department"]

    def clean(self):
        data=super().clean();order=data.get('level_order');department=data.get('department')
        valid={'KINDER':range(0,1),'ELEMENTARY':range(1,7),'JHS':range(7,11)}
        if order is not None and department in valid and order not in valid[department]:
            self.add_error('level_order','Use 0 for Kindergarten, 1-6 for Elementary, or 7-10 for Junior High School.')
        if self.instance.pk and self.instance.sections.exists():
            for field in ['level_order','department']:
                if field in data and data[field]!=getattr(self.instance,field):self.add_error(field,'This grade level has class sections. Create a separate grade level instead of changing their historical classification.')
        return data


class SectionForm(StyledModelForm):
    class Meta:
        model = ClassSection
        fields = ["name", "grade_level", "school_year", "adviser"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        eligible = Q(role="TEACHER", is_active=True)
        if self.instance.adviser_id:
            eligible |= Q(pk=self.instance.adviser_id)
        self.fields["adviser"].queryset = get_user_model().objects.filter(eligible).order_by("username")

    def clean(self):
        data = super().clean()
        if self.instance.pk:
            has_records = any(getattr(self.instance, relation).exists() for relation in (
                "students", "teaching_assignments", "learning_materials", "lesson_plans",
                "learning_requirements", "lesson_schedules", "attendance_records", "gradebooks", "gate_records",
            ))
            if has_records:
                for field in ("grade_level", "school_year"):
                    value = data.get(field)
                    if value and value.pk != getattr(self.instance, field + "_id"):
                        self.add_error(field, "This section has linked records. Create a new section for a different grade or school year to preserve its history.")
        return data


def available_setup_sections():
    """Only sections whose required parent records can be resolved."""
    return ClassSection.objects.filter(
        school_year_id__in=SchoolYear.objects.values('pk'),
        grade_level_id__in=GradeLevel.objects.values('pk'),
    ).select_related('grade_level', 'school_year').order_by('grade_level__level_order', 'name', 'pk')


class StudentForm(StyledModelForm):
    class Meta:
        model = Student
        fields = ["lrn", "first_name", "middle_name", "last_name", "birth_date", "status", "section"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Imported or manually edited databases can contain orphan references.
        # Do not render or accept a section whose label would dereference a
        # missing parent; preserve the underlying records for separate repair.
        self.fields['section'].queryset = available_setup_sections()
        self.fields['section'].help_text = 'Only sections with an existing school year and grade level are available. Check Class Sections if a section is missing.'

    def clean_lrn(self):
        value = self.cleaned_data["lrn"]
        if not value.isascii() or not value.isdigit() or len(value) != 12:
            raise forms.ValidationError("LRN must contain exactly 12 digits (0-9).")
        return value

    def clean_birth_date(self):
        value = self.cleaned_data.get("birth_date")
        if value and value > timezone.localdate():
            raise forms.ValidationError("Birth date cannot be in the future.")
        return value


class SubjectForm(StyledModelForm):
    class Meta:
        model = Subject
        fields = ["name", "grade_levels", "is_active"]
        labels = {'grade_levels': 'Grade Levels'}
        widgets = {'grade_levels': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.instance.code:
            self.instance.code = 'SUB-' + uuid4().hex[:16].upper()
        self.fields['grade_levels'].required = True
        self.fields['grade_levels'].widget.attrs['class'] = 'subject-grade-options'

    def clean_grade_levels(self):
        levels = self.cleaned_data['grade_levels']
        if self.instance.pk:
            used = set(self.instance.teaching_assignments.filter(is_active=True, section__in=available_setup_sections()).values_list('section__grade_level_id', flat=True))
            if not used.issubset(set(levels.values_list('pk', flat=True))):
                raise forms.ValidationError('Keep grade levels used by active teacher assignments. Deactivate those assignments before removing their grade levels.')
        return levels


class TeachingAssignmentForm(StyledModelForm):
    class Meta:
        model = TeachingAssignment
        fields = ["teacher", "subject", "section", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['section'].queryset = available_setup_sections()
        self.fields['section'].help_text = 'Only sections with an existing school year and grade level are available. Check Class Sections if a section is missing.'
        eligible = Q(role="TEACHER", is_active=True)
        if self.instance.teacher_id:
            eligible |= Q(pk=self.instance.teacher_id)
        self.fields["teacher"].queryset = get_user_model().objects.filter(eligible).order_by("username")
        section_value = self.data.get('section') if self.is_bound else self.initial.get('section', self.instance.section_id)
        historical = self.instance if self.instance.pk else None
        if self.is_bound and historical and str(self.data.get('teacher', '')) != str(historical.teacher_id):
            historical = None
        self.fields['subject'].queryset = assignment_subjects(section_value, historical)
        self.fields['subject'].help_text = 'Select a section first to see subjects applicable to its grade level.'
        self.order_fields(['teacher', 'section', 'subject', 'is_active', 'edit_version'])

    def clean(self):
        data = super().clean()
        subject = data.get("subject")
        if data.get("is_active") and subject and not subject.is_active:
            self.add_error("subject", "Select an active subject for an active teaching assignment, or leave this assignment inactive.")
        if self.instance.pk and any(data.get(field) and data[field].pk!=getattr(self.instance,field+'_id') for field in ['teacher','subject','section']):
            if self.instance.section.gradebooks.filter(subject_id=self.instance.subject_id,teacher_id=self.instance.teacher_id).exists():
                self.add_error(None,'This assignment has saved gradebooks. Deactivate it and create a new assignment instead of reassigning its historical subject/class/teacher.')
        return data


def assignment_subjects(section_value, assignment=None):
    try:
        section = available_setup_sections().filter(pk=section_value).first()
    except (ValueError, TypeError, OverflowError):
        section = None
    if not section:
        return Subject.objects.none()
    eligible = Q(grade_levels=section.grade_level_id)
    # Preserve the subject on an existing historical assignment without granting
    # an unconfigured subject to newly created assignments or another section.
    if assignment and assignment.section_id == section.pk:
        eligible |= Q(pk=assignment.subject_id)
    return Subject.objects.filter(eligible).distinct().order_by('name', 'pk')


class GradingPeriodForm(StyledModelForm):
    class Meta:
        model = GradingPeriod
        fields = ["name", "school_year", "grading_scheme", "order", "start_date", "end_date"]

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['grading_scheme'].required=False
        self.fields['grading_scheme'].label='Periods per school year'
        self.fields['grading_scheme'].choices=[('QUARTER','4 quarters per year (1st–4th Quarter)'),('TERM','3 terms per year (Term 1–3)')]
        self.fields['grading_scheme'].help_text='This describes the number of periods in a year, not the selected period number.'
        self.fields['order'].label='Period number'
        self.fields['order'].help_text='Use 1 for the first period, 2 for the second, and so on. This is separate from the number of periods per year.'
        self.fields['name'].help_text='For example: 1st Quarter for period number 1 in a four-quarter calendar, or Term 1 in a three-term calendar.'
        self.fields['school_year'].help_text='New periods follow the grading calendar configured in School Years.'
        if self.instance.pk:self.fields['grading_scheme'].disabled=True
        else:self.fields['grading_scheme'].widget=forms.HiddenInput()
        self.fields['start_date'].help_text='Use the confirmed start of this period. New periods follow the selected school year’s calendar type.'
        self.fields['end_date'].help_text='Use the confirmed end of the same period; dates may not overlap another period of the same calendar type.'
        self.fields['start_date'].label='Period start date'
        self.fields['end_date'].label='Period end date'
        if (self.instance.pk and self.instance.start_date and self.instance.end_date
                and SchoolYear.objects.filter(pk=self.instance.school_year_id, start_date=self.instance.start_date, end_date=self.instance.end_date).exists()):
            self.fields['end_date'].help_text='These saved dates cover the entire school year. Enter the confirmed dates of this grading period only.'

    def clean_order(self):
        value=self.cleaned_data['order']
        if not 1<=value<=4:raise forms.ValidationError('Use order 1-3 for terms or 1-4 for legacy quarters.')
        return value

    def clean(self):
        data = super().clean()
        if data.get('school_year'):
            data['grading_scheme']=self.instance.grading_scheme if self.instance.pk else data['school_year'].grading_scheme
            self.instance.grading_scheme=data['grading_scheme']
        if self.instance.pk and self.instance.gradebooks.exists():
            if data.get('order') is not None and data['order']!=self.instance.order:self.add_error('order','This period has gradebooks. Its grading period order cannot change.')
            year = data.get("school_year")
            if year and year.pk != self.instance.school_year_id:
                self.add_error("school_year", "This period has gradebooks. Its school year cannot change.")
            from .models import GradeAssessment
            dates = GradeAssessment.objects.filter(gradebook__period=self.instance)
            if data.get("start_date") and dates.filter(Q(assessment_date__lt=data["start_date"]) | Q(due_date__lt=data["start_date"])).exists():
                self.add_error("start_date", "This start date would exclude an existing assessment.")
            if data.get("end_date") and dates.filter(Q(assessment_date__gt=data["end_date"]) | Q(due_date__gt=data["end_date"])).exists():
                self.add_error("end_date", "This end date would exclude an existing assessment or due date.")
        start,end=data.get('start_date'),data.get('end_date')
        if data.get('grading_scheme')=='TERM':
            if not start:self.add_error('start_date','Enter the confirmed term start date.')
            if not end:self.add_error('end_date','Enter the confirmed term end date.')
            if start and end and data.get('school_year') and data.get('order'):
                others=GradingPeriod.objects.filter(school_year=data['school_year'],grading_scheme='TERM').exclude(pk=self.instance.pk)
                if others.filter(order__lt=data['order'],end_date__gte=start).exists() or others.filter(order__gt=data['order'],start_date__lte=end).exists():
                    self.add_error('start_date','Term dates must follow their term order without overlap.')
        if data.get('school_year') and (start or end):
            # Reject known overlapping days without inventing an unknown end/start.
            conflict=Q(pk__in=[])
            for boundary in (start,end):
                if boundary:conflict|=Q(start_date__lte=boundary,end_date__gte=boundary)
            if start and end:
                conflict|=Q(start_date__range=(start,end))|Q(end_date__range=(start,end))
            overlap=GradingPeriod.objects.filter(school_year=data['school_year'],grading_scheme=data.get('grading_scheme','QUARTER')).exclude(pk=self.instance.pk).filter(conflict)
            if overlap.exists():self.add_error('start_date' if start else 'end_date','These dates overlap another grading period of the same calendar type.')
        return data
