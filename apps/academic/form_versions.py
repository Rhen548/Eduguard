"""Reject stale edit forms without changing the database schema."""
from django import forms


def model_version(instance):
    return f"{instance._meta.label_lower}:{instance.pk}:{instance.updated_at.isoformat()}"


class EditVersionMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.expected_edit_version = model_version(self.instance) if self.instance.pk else None
        if self.expected_edit_version:
            self.fields["edit_version"] = forms.CharField(initial=self.expected_edit_version, widget=forms.HiddenInput, max_length=200)

    def clean(self):
        data = super().clean()
        if self.expected_edit_version and data.get("edit_version") != self.expected_edit_version:
            self.add_error(None, "This record changed or its version is missing. Reload the page and review the latest details before saving.")
        return data
