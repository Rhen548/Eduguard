from django import forms
from django.utils import timezone

from .material_forms import available_material_sections


class AttendanceFilterForm(forms.Form):
    section = forms.ModelChoiceField(queryset=None, required=False, widget=forms.Select(attrs={"class": "select-input"}))
    date = forms.DateField(required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "text-input"}))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].queryset = available_material_sections(user)
        self.fields["section"].empty_label = "Choose a class section"
        self.fields["date"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_date(self):
        value = self.cleaned_data.get("date") or timezone.localdate()
        if value > timezone.localdate():
            raise forms.ValidationError("Choose today or a previous date.")
        return value


class AttendanceScanForm(forms.Form):
    date = forms.DateField()
    qr = forms.RegexField(regex=r"\AEDUGUARD-STUDENT:[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z", max_length=60)
    action = forms.ChoiceField(choices=[("time_in", "Time-in"), ("time_out", "Time-out")])
    section = forms.ModelChoiceField(queryset=None)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].queryset = available_material_sections(user)
