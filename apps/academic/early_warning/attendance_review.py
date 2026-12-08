"""Reviewed attendance evidence; no inferred absences, QR edits, or SMS."""
from django import forms
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ..models import AttendanceDayReview,AttendanceRecord,ClassSection,Student
from ..access import teacher_section_access
from ..views import user_role


def sections_for(user):
    if not user.is_authenticated or not user.is_active:raise PermissionDenied
    role=user_role(user)
    sections=ClassSection.objects.select_related('school_year','grade_level')
    if role=='admin':return sections
    if role=='teacher':return sections.filter(teacher_section_access(user)).filter(
        Q(school_year__is_active=True)|Q(gradebooks__early_warning_demo__isnull=False)).distinct()
    raise PermissionDenied('Attendance review is limited to Principal and assigned Teachers.')


def current_review(section,day,as_of=None):
    rows=AttendanceDayReview.objects.filter(section=section,school_date=day)
    if as_of is not None:rows=rows.filter(reviewed_at__lte=as_of)
    review=rows.order_by('-version').first()
    if review:review.verify_integrity()
    return review


def review_roster(section,day):
    previous=current_review(section,day)
    if previous:
        return Student.objects.filter(pk__in=previous.roster).order_by('last_name','first_name','pk'),previous
    return Student.objects.filter(section=section,status='ACTIVE').order_by('last_name','first_name','pk'),None


class ReviewSelection(forms.Form):
    section=forms.ModelChoiceField(queryset=None)
    date=forms.DateField(widget=forms.DateInput(attrs={'type':'date'}))
    def __init__(self,*args,user,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['section'].queryset=sections_for(user)
        self.fields['date'].widget.attrs['max']=timezone.localdate().isoformat()
    def clean_date(self):
        value=self.cleaned_data['date']
        if value>timezone.localdate():raise forms.ValidationError('Choose today or a previous date.')
        return value


class DayReviewForm(forms.Form):
    confirm=forms.BooleanField(label='I verified the day type, roster and attendance statuses.')
    version=forms.IntegerField(min_value=0,widget=forms.HiddenInput)
    is_school_day=forms.ChoiceField(label='Day classification',choices=[('yes','School day'),('no','Non-school day / classes suspended')])
    reason=forms.CharField(max_length=1000,widget=forms.Textarea(attrs={'rows':2}),label='Basis / correction note')
    def __init__(self,*args,section,day,**kwargs):
        self.section,self.day=section,day
        self.students,self.previous=review_roster(section,day)
        self.students=list(self.students)
        initial=kwargs.setdefault('initial',{})
        initial.update(version=self.previous.version if self.previous else 0,
                       is_school_day='yes' if not self.previous or self.previous.is_school_day else 'no')
        scanned=set(AttendanceRecord.objects.filter(section=section,attendance_date=day).values_list('student_id',flat=True))
        super().__init__(*args,**kwargs)
        for student in self.students:
            key='student_'+str(student.pk)
            value=self.previous.statuses[str(student.pk)] if self.previous else 'PRESENT' if student.pk in scanned else 'UNKNOWN'
            self.fields[key]=forms.ChoiceField(label=f'{student.last_name}, {student.first_name} · Student ID {student.pk}',
                choices=[('UNKNOWN','Unknown / not reviewed'),('PRESENT','Present — verified'),('ABSENT','Absent — verified')],initial=value)
    def clean(self):
        data=super().clean()
        if data.get('is_school_day')=='no':
            for student in self.students:data['student_'+str(student.pk)]='UNKNOWN'
        return data


def save_review(user,section,day,data):
    if not sections_for(user).filter(pk=section.pk).exists():raise PermissionDenied
    with transaction.atomic():
        ClassSection.objects.select_for_update().get(pk=section.pk)
        students,previous=review_roster(section,day)
        version=previous.version if previous else 0
        if data.get('version')!=version:raise ValidationError('Another staff member reviewed this date. Reload before saving.')
        roster=list(students.values_list('pk',flat=True))
        statuses={str(pk):data.get('student_'+str(pk),'UNKNOWN') for pk in roster}
        school=data['is_school_day']=='yes'
        if not school:statuses={str(pk):'UNKNOWN' for pk in roster}
        return AttendanceDayReview.objects.create(section=section,school_date=day,version=version+1,
            is_school_day=school,roster=roster,statuses=statuses,reason=data['reason'].strip(),reviewed_by=user,reviewed_at=timezone.now())
