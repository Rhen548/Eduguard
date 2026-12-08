from pathlib import Path

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods, require_safe

from .material_forms import LearningMaterialForm, available_material_sections
from .models import LearningMaterial
from .views import _page, authorized_page, user_role
from .access import teacher_section_access


def visible_materials(user):
    materials = LearningMaterial.objects.select_related(
        "section__grade_level", "section__school_year", "uploaded_by"
    )
    if user_role(user) != "admin":
        materials = materials.filter(section__school_year__is_active=True).filter(
            teacher_section_access(user, "section__")
        ).distinct()
    return materials


def editable_materials(user):
    materials = visible_materials(user)
    return materials if user_role(user) == "admin" else materials.filter(uploaded_by=user)


@authorized_page("learning_materials")
@require_safe
def material_list(request):
    materials = visible_materials(request.user)
    sections = available_material_sections(request.user)
    search = request.GET.get("q", "").strip()[:200]
    section_id = request.GET.get("section", "")
    if search:
        materials = materials.filter(Q(title__icontains=search) | Q(description__icontains=search))
    if section_id:
        # Validate against the allowed sections, including tampered URLs.
        section = get_object_or_404(sections, pk=section_id) if section_id.isdecimal() and len(section_id) < 19 else None
        if section is None:
            raise Http404("Section not found.")
        materials = materials.filter(section=section)
    page = Paginator(materials, 20).get_page(request.GET.get("page"))
    return _page(
        request, "learning_materials", "learning_materials", "Learning Materials",
        "Upload and access class resources.",
        material_page=page, material_sections=sections, search=search,
        selected_section=section_id,
    )


@authorized_page("learning_materials")
@require_http_methods(["GET", "POST"])
def material_upload(request):
    form = LearningMaterialForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        material = form.save(commit=False)
        material.uploaded_by = request.user
        material.original_filename = Path(form.cleaned_data["file"].name).name
        material.file_size = form.cleaned_data["file"].size
        try:
            with transaction.atomic():
                if not available_material_sections(request.user).filter(pk=material.section_id).exists():
                    form.add_error("section", "Your class access changed. Reload and check your assignment before uploading.")
                else:
                    material.save()
        except Exception:
            # Remove only this newly stored file if the database write fails.
            if material.file and material.file._committed:
                material.file.delete(save=False)
            raise
        if not form.errors:
            messages.success(request, "Learning material uploaded successfully.")
            return redirect("academic:learning_materials")
    return _material_form_page(request, form, "Upload Learning Material")


@authorized_page("learning_materials")
@require_http_methods(["GET", "POST"])
def material_edit(request, pk):
    with transaction.atomic():
        materials = editable_materials(request.user)
        if request.method == "POST":
            materials = materials.select_for_update()
        material = get_object_or_404(materials, pk=pk)
        form = LearningMaterialForm(request.POST if request.method == "POST" else None, instance=material, user=request.user)
        if request.method == "POST" and form.is_valid():
            if not editable_materials(request.user).filter(pk=pk).exists() or not available_material_sections(request.user).filter(pk=material.section_id).exists():
                form.add_error(None, "Your class access changed. Reload and check your assignment before saving.")
            else:
                material.save(update_fields=["title", "description", "section", "updated_at"])
                messages.success(request, "Learning material details updated.")
                return redirect("academic:learning_materials")
    return _material_form_page(request, form, "Edit Learning Material", material)


def _material_form_page(request, form, title, material=None):
    return _page(
        request, "learning_material_form", "learning_materials", title,
        "Manage resources for your classes.", form=form, material=material,
    )


@authorized_page("learning_materials")
@require_safe
def material_download(request, pk):
    material = get_object_or_404(visible_materials(request.user), pk=pk)
    try:
        document = material.file.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404("The document is unavailable. Contact an administrator.")
    response = FileResponse(
        document, as_attachment=True, filename=material.original_filename,
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
