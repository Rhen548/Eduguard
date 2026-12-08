from decimal import Decimal
from django import forms
from django.utils import timezone
from django.db.models import Q

from .grade_services import teaching_choices,subject_profile,assessment_categories,GRADE_4_10_KEY,GRADE_4_10_WEIGHTS
from .models import Gradebook, GradeAssessment, GradeScore, GradingPeriod, Student,GradePolicy,GradeSubjectRule,SchoolYear,GradeLevel,ClassSection,Subject
from .submission_tracking import SubmissionForm, submission_values


def current_calendar():
    # Compare each column to a literal: existing MySQL tables can have different
    # collations, so a direct column-to-column text comparison can raise 1267.
    condition = Q(pk__in=[])
    for scheme, _ in SchoolYear.GradingScheme.choices:
        condition |= Q(grading_scheme=scheme, school_year__grading_scheme=scheme)
    return condition


class BookForm(forms.Form):
    assignment = forms.ModelChoiceField(queryset=None, label="Your subject / class assignment")
    period = forms.ModelChoiceField(queryset=GradingPeriod.objects.filter(current_calendar(),school_year__is_active=True,order__gte=1,order__lte=4))
    profile = forms.ChoiceField(required=False,choices=[("", "Automatically selected from subject")] + list(Gradebook.Profile.choices),widget=forms.HiddenInput)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignment"].queryset = teaching_choices(user)
        if not self.fields['assignment'].queryset.exists():
            self.fields['assignment'].help_text='No active subject teaching assignment is available. Ask the Principal or ICT Coordinator to assign your subject and class first.'
        if not self.fields['period'].queryset.exists():
            self.fields['period'].help_text='No grading periods are configured in active school years. Ask the Principal or ICT Coordinator to set them up first.'

    def clean(self):
        data = super().clean()
        assignment, period = data.get("assignment"), data.get("period")
        if assignment and period and assignment.section.school_year_id != period.school_year_id:
            self.add_error("period", "Choose a grading period from this class's school year.")
        if assignment:
            profile=subject_profile(assignment.subject,assignment.section)
            if not profile:self.add_error("assignment","This subject needs a grading-category mapping. Ask the Principal to configure it in Grade Settings.")
            else:data["profile"]=profile
        return data


class AssessmentForm(forms.ModelForm):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    reason = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}))

    class Meta:
        model = GradeAssessment
        fields = ["title", "category", "max_score", "assessment_date", "due_date"]
        widgets = {"assessment_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}), "due_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}

    def __init__(self, *args, book, **kwargs):
        self.book = book
        super().__init__(*args, **kwargs)
        self.initial["version"] = book.version
        if book.profile=="KINDER":
            self.fields['title'].label = 'Competency / indicator'
            self.fields['assessment_date'].label = 'Observation date'
            self.fields['due_date'].label = 'Review date'
            self.fields['due_date'].required = False
            self.fields['due_date'].help_text = 'Defaults to the observation date.'
            self.fields["category"].choices=[("KD","Kindergarten competency / observation")]
            self.initial["category"]="KD"
            self.fields["category"].disabled=True
            self.fields["max_score"].required=False
            self.fields["max_score"].widget=forms.HiddenInput()
        else:
            self.fields["category"].choices=[c for c in GradeAssessment.Category.choices if c[0]!="KD"]
            self.fields['category'].choices = assessment_categories(book)
            self.fields["max_score"].required=True
        self.fields["max_score"].min_value = Decimal("0.01")
        self.fields["max_score"].widget.attrs["min"] = "0.01"
        if self.instance.pk:
            self.fields["reason"].required = True
        else:
            self.fields.pop("reason")

    def clean(self):
        data = super().clean()
        date, due = data.get("assessment_date"), data.get("due_date")
        if self.book.profile == 'KINDER' and date and not due:
            data['due_date'] = due = date
        if date and due and due < date:
            self.add_error("due_date", "Due date cannot precede the assessment date.")
        for field in ["assessment_date", "due_date"]:
            value = data.get(field)
            period=self.book.period
            if value and ((period.start_date and value < period.start_date) or (period.end_date and value > period.end_date)):
                self.add_error(field, "Date must be within the configured grading period.")
            elif value and ((period.school_year.start_date and value < period.school_year.start_date) or (period.school_year.end_date and value > period.school_year.end_date)):
                self.add_error(field,"Date must be within the configured school year, even when quarter dates are not set.")
        if self.instance.pk:
            scored = self.instance.scores.exclude(raw_score=None) if self.book.profile!='KINDER' else self.instance.scores.exclude(descriptive_rating='',observation='')
            maximum = data.get("max_score")
            if maximum is not None and scored.filter(raw_score__gt=maximum).exists():
                self.add_error("max_score", "Maximum score cannot be lower than an already saved raw score.")
            if date and date > timezone.localdate() and scored.exists():
                self.add_error("assessment_date", "A scored assessment cannot be moved into the future.")
            if date and self.instance.scores.filter(Q(submitted_on__lt=date)|Q(submission_as_of__lt=date)).exists():
                self.add_error('assessment_date', 'This date would follow an existing submission or confirmation date. Review those records first.')
        return data

    def clean_max_score(self):
        value = self.cleaned_data["max_score"]
        if self.book.profile=="KINDER":return None
        if value <= 0:
            raise forms.ValidationError("Maximum score must be greater than zero.")
        return value


class WeightForm(forms.Form):
    profile = forms.ChoiceField(label="Confirmed subject category")
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    reason = forms.CharField(max_length=1000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, book, **kwargs):
        super().__init__(*args, **kwargs)
        # Category names must not advertise legacy weights when the applied
        # policy uses different weights. Kindergarten is determined by the class.
        self.fields['profile'].choices = (
            [(Gradebook.Profile.KINDER, Gradebook.Profile.KINDER.label)]
            if book.profile == Gradebook.Profile.KINDER
            else GradeSubjectRule._meta.get_field('profile').choices
        )


class ScoresForm(forms.Form):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    reason = forms.CharField(max_length=1000, label="Recording / correction note", widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, assessment, scores, **kwargs):
        super().__init__(*args, **kwargs)
        self.assessment, self.scores = assessment, scores
        self.initial["version"] = assessment.gradebook.version
        for score in scores:
            self.fields[f"score_{score.pk}"] = forms.DecimalField(required=False, min_value=0, max_value=assessment.max_score,
                max_digits=8, decimal_places=2, initial=score.raw_score, label=f"{score.enrollment.student}: raw score")
            self.fields[f"submitted_{score.pk}"] = forms.DateField(required=False, initial=score.submitted_on,
                label="Actual submission date", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "min": assessment.assessment_date.isoformat(), "max": timezone.localdate().isoformat()}))
            self.fields[f"status_{score.pk}"] = forms.ChoiceField(required=False, choices=GradeScore.SubmissionStatus.choices,
                initial=score.submission_status, label='Submission status', widget=forms.Select(attrs={'data-submission-status': ''}))
            self.fields[f"asof_{score.pk}"] = forms.DateField(required=False, initial=score.submission_as_of,
                label='Not submitted as of', widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'min': assessment.assessment_date.isoformat(), 'max': timezone.localdate().isoformat()}))

    def clean(self):
        data = super().clean()
        for score in self.scores:
            status_name, date_name, asof_name = f'status_{score.pk}', f'submitted_{score.pk}', f'asof_{score.pk}'
            if date_name not in data: continue
            submitted = data[date_name]
            if status_name not in self.data:
                # Existing score-entry clients may still post the original date
                # field. An unchanged date must preserve confirmed review metadata.
                values = submission_values(score) if submitted == score.submitted_on else {
                    'submission_status': GradeScore.SubmissionStatus.SUBMITTED if submitted else GradeScore.SubmissionStatus.UNKNOWN,
                    'submitted_on': submitted, 'submission_as_of': None}
            else:
                if asof_name not in self.data:
                    self.add_error(asof_name, 'Submission review data is incomplete. Reload before saving.')
                    continue
                values = {'submission_status': data.get(status_name), 'submitted_on': submitted, 'submission_as_of': data.get(asof_name)}
            review = SubmissionForm(values, assessment=self.assessment)
            if review.is_valid():
                data[f'submission_{score.pk}'] = review.cleaned_data
            else:
                names = {'submission_status': status_name, 'submitted_on': date_name, 'submission_as_of': asof_name}
                for field, errors in review.errors.items():
                    self.add_error(names.get(field), errors)
        return data


class AddStudentForm(forms.Form):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    student = forms.ModelChoiceField(queryset=None)

    def __init__(self, *args, book, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["version"] = book.version
        self.fields["student"].queryset = Student.objects.filter(section=book.section, status=Student.Status.ACTIVE).exclude(pk__in=book.enrollments.filter(is_active=True).values("student_id"))


class RecordFilter(forms.Form):
    school_year=forms.ModelChoiceField(queryset=SchoolYear.objects.all())
    grade=forms.ModelChoiceField(queryset=GradeLevel.objects.filter(level_order__lte=10),label="Grade level")
    section=forms.ModelChoiceField(queryset=ClassSection.objects.select_related("grade_level","school_year"))
    subject=forms.ModelChoiceField(queryset=Subject.objects.all())
    period=forms.ModelChoiceField(queryset=GradingPeriod.objects.filter(order__gte=1,order__lte=4),label="Grading period")

    def __init__(self,*args,user=None,**kwargs):
        super().__init__(*args,**kwargs)
        if user is not None:
            from .views import user_role
            history=Gradebook.objects.all() if user_role(user)=='admin' else Gradebook.objects.filter(teacher=user)
            self.fields['period'].queryset=self.fields['period'].queryset.filter(current_calendar()|Q(pk__in=history.values('period_id')))
            if user_role(user)=='teacher':
                assignments=teaching_choices(user)
                books=Gradebook.objects.filter(teacher=user)
                self.fields['section'].queryset=self.fields['section'].queryset.filter(Q(pk__in=assignments.values('section_id'))|Q(pk__in=books.values('section_id')))
                self.fields['subject'].queryset=self.fields['subject'].queryset.filter(Q(pk__in=assignments.values('subject_id'))|Q(pk__in=books.values('subject_id')))

    def clean(self):
        data=super().clean();section=data.get("section");period=data.get("period")
        if section and data.get("school_year") and section.school_year_id!=data["school_year"].pk:self.add_error("section","Choose a section in this school year.")
        if section and data.get("grade") and section.grade_level_id!=data["grade"].pk:self.add_error("section","Choose a section in this grade level.")
        if period and data.get("school_year") and period.school_year_id!=data["school_year"].pk:self.add_error("period","Choose a period in this school year.")
        return data


class RemovalForm(forms.Form):
    version=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    reason=forms.CharField(max_length=1000,widget=forms.Textarea(attrs={"rows":2}))
    confirm=forms.BooleanField(label="I confirm this change. Previous scores remain stored for audit and restoration.")


class PolicyForm(forms.ModelForm):
    activate=forms.BooleanField(required=False,initial=True,label="Use for new gradebooks")
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['transmutation'].required=False
        self.fields['transmutation'].help_text='Use [] while pending, or confirmed thresholds such as [{"minimum":0,"grade":60}]. Create a new version rather than editing historical policies.'
    class Meta:
        model=GradePolicy
        fields=["name","weights","transmutation","passing_grade","reference"]
        widgets={"weights":forms.Textarea(attrs={"rows":5}),"transmutation":forms.Textarea(attrs={"rows":8}),"reference":forms.Textarea(attrs={"rows":3})}

    def clean_weights(self):
        weights=self.cleaned_data["weights"]
        required={"LANGUAGE","MATH_SCIENCE","SKILLS"}
        if not isinstance(weights,dict) or not required.issubset(weights) or set(weights)-required-{GRADE_4_10_KEY}:raise forms.ValidationError("Supply LANGUAGE, MATH_SCIENCE and SKILLS; optional GRADE_4_10 is 20/50/30.")
        weights={**weights,GRADE_4_10_KEY:weights.get(GRADE_4_10_KEY,GRADE_4_10_WEIGHTS)}
        if weights[GRADE_4_10_KEY]!=GRADE_4_10_WEIGHTS:raise forms.ValidationError('Grades 4-10 require Written Works 20%, Performance Tasks 50%, Examination 30%.')
        try:
            for values in weights.values():
                if not isinstance(values,list) or len(values)!=3 or any(isinstance(v,bool) for v in values):raise ValueError()
                nums=[Decimal(str(v)) for v in values]
                if any(not v.is_finite() or v<0 or v>100 for v in nums) or sum(nums)!=100:raise ValueError()
        except (ValueError,TypeError,ArithmeticError):raise forms.ValidationError("Each group needs three nonnegative weights totaling exactly 100.")
        return weights

    def clean_transmutation(self):
        table=self.cleaned_data["transmutation"]
        if table is None:return []
        if not isinstance(table,list):raise forms.ValidationError("Use a list of minimum/grade thresholds, or [] while unconfirmed.")
        if not table:return []
        previous=Decimal("-1");last_grade=-1
        try:
            for i,item in enumerate(table):
                value=Decimal(str(item["minimum"]));grade=item["grade"]
                if not value.is_finite() or value<0 or value>100 or value!=value.quantize(Decimal("0.01")) or value<=previous or (i==0 and value!=0):raise ValueError()
                if isinstance(grade,bool) or not isinstance(grade,int) or not 0<=grade<=100 or grade<last_grade:raise ValueError()
                previous=value;last_grade=grade
        except (KeyError,ValueError,TypeError,ArithmeticError):raise forms.ValidationError("Use increasing minimum thresholds from 0 to 100, with nondecreasing integer grades from 0 to 100.")
        return table

    def clean_passing_grade(self):
        value=self.cleaned_data["passing_grade"]
        if value>100:raise forms.ValidationError("Passing grade cannot exceed 100.")
        return value


class SubjectRuleForm(forms.ModelForm):
    class Meta:
        model=GradeSubjectRule
        fields=["subject","profile"]


class AdoptPolicyForm(forms.Form):
    version=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    policy=forms.ModelChoiceField(queryset=GradePolicy.objects.all())
    reason=forms.CharField(max_length=1000,widget=forms.Textarea(attrs={"rows":2}))
