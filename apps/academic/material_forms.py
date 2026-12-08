from pathlib import Path
from zipfile import BadZipFile, ZipFile

from django import forms
from django.core.exceptions import ValidationError

from .models import ClassSection, LearningMaterial
from .access import teacher_section_access
from .form_versions import EditVersionMixin


MAX_MATERIAL_SIZE = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".ppt", ".pptx"}


def validate_material_file(upload):
    extension = Path(upload.name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValidationError("Use a PDF, Word (.doc/.docx), or PowerPoint (.ppt/.pptx) file.")
    if not upload.size or upload.size > MAX_MATERIAL_SIZE:
        raise ValidationError("Choose a non-empty file no larger than 10 MB.")
    try:
        signature = upload.read(8)
        if extension == ".pdf":
            valid = signature.startswith(b"%PDF-")
        elif extension in {".doc", ".ppt"}:
            valid = signature == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        else:
            upload.seek(0)
            with ZipFile(upload) as archive:
                names = set(archive.namelist())
                expected = "word/document.xml" if extension == ".docx" else "ppt/presentation.xml"
                valid = "[Content_Types].xml" in names and expected in names
                valid = valid and not any("vbaproject" in name.lower() for name in names)
        if not valid:
            raise ValidationError("The file contents do not match a supported document format.")
    except (BadZipFile, OSError, ValueError):
        raise ValidationError("The document could not be read. Choose a valid file.")
    finally:
        upload.seek(0)
    return upload


def available_material_sections(user):
    sections = ClassSection.objects.select_related("grade_level", "school_year").order_by(
        "-school_year__name", "grade_level__level_order", "name"
    )
    if not user.is_superuser and user.role != "ADMIN":
        sections = sections.filter(school_year__is_active=True).filter(teacher_section_access(user)).distinct()
    return sections


class LearningMaterialForm(EditVersionMixin, forms.ModelForm):
    class Meta:
        model = LearningMaterial
        fields = ["title", "section", "description", "file"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "text-input"}),
            "section": forms.Select(attrs={"class": "select-input full-width"}),
            "description": forms.Textarea(attrs={"class": "text-input", "rows": 4}),
            "file": forms.FileInput(attrs={"accept": ".pdf,.doc,.docx,.ppt,.pptx"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].queryset = available_material_sections(user)
        if self.instance.pk:
            # Editing metadata never replaces or removes the stored document.
            self.fields.pop("file")

    def clean_file(self):
        return validate_material_file(self.cleaned_data["file"])
