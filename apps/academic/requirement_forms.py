from django import forms

from .material_forms import available_material_sections
from .models import LearningRequirement, RequirementRecord
from .form_versions import EditVersionMixin


class LearningRequirementForm(EditVersionMixin, forms.ModelForm):
    class Meta:
        model = LearningRequirement
        fields = ["title", "subject", "section", "description", "due_date"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "text-input"}),
            "subject": forms.TextInput(attrs={"class": "text-input"}),
            "section": forms.Select(attrs={"class": "select-input full-width"}),
            "description": forms.Textarea(attrs={"class": "text-input", "rows": 3}),
            "due_date": forms.DateInput(attrs={"class": "text-input", "type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].queryset = available_material_sections(user)
        if self.instance.pk:
            # A requirement's roster belongs to its original section.
            self.fields.pop("section")


class RequirementStatusForm(EditVersionMixin, forms.ModelForm):
    class Meta:
        model = RequirementRecord
        fields = ["status", "notes"]
        widgets = {
            "status": forms.Select(attrs={"class": "select-input full-width"}),
            "notes": forms.Textarea(attrs={"class": "text-input", "rows": 3}),
        }
