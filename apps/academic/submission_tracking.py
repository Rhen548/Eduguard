"""Shared submission validation; recording a score never implies a submission."""
from django import forms
from django.utils import timezone
from .models import GradeScore

SUBMISSION_FIELDS = ('submission_status', 'submitted_on', 'submission_as_of')
SUBMISSION_WRITE_FIELDS = (*SUBMISSION_FIELDS, 'submission_recorded_at', 'submission_recorded_by')


def submission_values(score):
    return {name: getattr(score, name) for name in SUBMISSION_FIELDS}


class SubmissionForm(forms.Form):
    submission_status = forms.ChoiceField(choices=GradeScore.SubmissionStatus.choices)
    submitted_on = forms.DateField(required=False)
    submission_as_of = forms.DateField(required=False)

    def __init__(self, *args, assessment, **kwargs):
        self.assessment = assessment
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        status = data.get('submission_status')
        submitted, as_of = data.get('submitted_on'), data.get('submission_as_of')
        if status == GradeScore.SubmissionStatus.SUBMITTED:
            if not submitted: self.add_error('submitted_on', 'Enter the actual submission date.')
            if as_of: self.add_error('submission_as_of', 'Submitted work must not have a not-submitted confirmation date.')
        elif status == GradeScore.SubmissionStatus.NOT_SUBMITTED:
            if submitted: self.add_error('submitted_on', 'Confirmed not submitted must not have a submission date.')
            if not as_of: self.add_error('submission_as_of', 'Enter the date as of which you confirmed no submission.')
        elif status == GradeScore.SubmissionStatus.UNKNOWN:
            if submitted: self.add_error('submitted_on', 'Choose Submitted to record an actual submission date.')
            if as_of: self.add_error('submission_as_of', 'Choose Confirmed not submitted to record this review date.')
        for name, value in [('submitted_on', submitted), ('submission_as_of', as_of)]:
            if value and value > timezone.localdate():
                self.add_error(name, 'Submission and review dates cannot be in the future.')
            elif value and value < self.assessment.assessment_date:
                self.add_error(name, 'Date cannot precede the assessment date.')
        return data


def parse_submission(payload, score):
    supplied = set(SUBMISSION_FIELDS).intersection(payload)
    if not supplied:
        return None  # Legacy score-only clients retain existing submission metadata.
    if supplied != set(SUBMISSION_FIELDS):
        raise forms.ValidationError('Submission data is incomplete. Reload before saving.')
    if any(payload[name] is not None and not isinstance(payload[name], str) for name in SUBMISSION_FIELDS):
        raise forms.ValidationError('Use a submission status and ISO date strings, or blank dates.')
    form = SubmissionForm({name: payload[name] for name in SUBMISSION_FIELDS}, assessment=score.assessment)
    if not form.is_valid():
        raise forms.ValidationError(form.errors.as_text())
    return form.cleaned_data


def apply_submission(score, values, actor, recorded_at):
    if values is None or submission_values(score) == values:
        return False
    for name in SUBMISSION_FIELDS:
        setattr(score, name, values[name])
    score.submission_recorded_at = recorded_at
    score.submission_recorded_by = actor
    return True
