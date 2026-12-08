from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..material_forms import MAX_MATERIAL_SIZE
from ..models import ClassSection, GradeLevel, LearningMaterial, SchoolYear


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class LearningMaterialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.teacher = User.objects.create_user(username="materials_teacher", role="TEACHER")
        cls.other = User.objects.create_user(username="other_teacher", role="TEACHER")
        cls.admin = User.objects.create_user(username="materials_admin", role="ADMIN")
        cls.guidance = User.objects.create_user(username="materials_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", school_year=cls.year, grade_level=grade, adviser=cls.teacher)
        cls.other_section = ClassSection.objects.create(name="Two", school_year=cls.year, grade_level=grade, adviser=cls.other)

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        setting = override_settings(MEDIA_ROOT=media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.client.force_login(self.teacher)
        self.list_url = reverse("academic:learning_materials")
        self.upload_url = reverse("academic:material_upload")

    def upload(self, section=None, filename="lesson.pdf", content=b"%PDF-1.4\nTest document\n%%EOF"):
        return self.client.post(self.upload_url, {
            "title": "Reading resource", "description": "For class discussion",
            "section": (section or self.section).pk,
            "file": SimpleUploadedFile(filename, content),
            # The server must ignore forged ownership.
            "uploaded_by": self.admin.pk,
        })

    def create_material(self, section=None, uploader=None, title="Existing material"):
        return LearningMaterial.objects.create(
            title=title, section=section or self.section,
            uploaded_by=uploader or self.teacher,
            file=SimpleUploadedFile("resource.pdf", b"%PDF-1.4\n%%EOF"),
            original_filename="resource.pdf", file_size=14,
        )

    def test_upload_list_download_round_trip(self):
        self.assertRedirects(self.upload(), self.list_url)
        material = LearningMaterial.objects.get()
        self.assertEqual(material.uploaded_by, self.teacher)
        self.assertNotIn("lesson.pdf", material.file.name)
        self.assertTrue(Path(material.file.path).is_file())
        self.assertContains(self.client.get(self.list_url), "Reading resource")
        response = self.client.get(reverse("academic:material_download", args=[material.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment;', response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
        response.close()

    def test_forged_section_upload_rejected(self):
        response = self.upload(self.other_section)
        self.assertEqual(response.status_code, 200)
        self.assertIn("section", response.context["form"].errors)
        self.assertEqual(LearningMaterial.objects.count(), 0)

    def test_other_section_is_hidden_from_list_download_and_edit(self):
        material = self.create_material(section=self.other_section, uploader=self.other, title="Other class secret")
        self.assertNotContains(self.client.get(self.list_url), "Other class secret")
        for route in ("material_download", "material_edit"):
            self.assertEqual(self.client.get(reverse(f"academic:{route}", args=[material.pk])).status_code, 404)
        self.assertEqual(self.client.get(self.list_url, {"section": self.other_section.pk}).status_code, 404)

    def test_cannot_edit_another_upload_even_in_own_section(self):
        material = self.create_material(uploader=self.admin)
        self.assertEqual(self.client.post(reverse("academic:material_edit", args=[material.pk]), {
            "title": "Forged edit", "section": self.section.pk,
        }).status_code, 404)
        material.refresh_from_db()
        self.assertEqual(material.title, "Existing material")

    def test_metadata_edit_preserves_file_and_owner(self):
        from ..form_versions import model_version
        material = self.create_material()
        original_name = material.file.name
        response = self.client.post(reverse("academic:material_edit", args=[material.pk]), {
            "edit_version": model_version(material),
            "title": "Updated title", "description": "New description", "section": self.section.pk,
            "uploaded_by": self.admin.pk, "file": SimpleUploadedFile("bad.exe", b"bad"),
        })
        self.assertRedirects(response, self.list_url)
        material.refresh_from_db()
        self.assertEqual(material.title, "Updated title")
        self.assertEqual(material.file.name, original_name)
        self.assertEqual(material.uploaded_by, self.teacher)

    def test_edit_cannot_move_material_to_unassigned_section(self):
        material = self.create_material()
        response = self.client.post(reverse("academic:material_edit", args=[material.pk]), {
            "title": "Moved", "section": self.other_section.pk,
        })
        self.assertIn("section", response.context["form"].errors)
        material.refresh_from_db()
        self.assertEqual(material.section, self.section)

    def test_admin_can_manage_all_sections(self):
        material = self.create_material(section=self.other_section, uploader=self.other)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.list_url), "Existing material")
        self.assertEqual(self.client.get(reverse("academic:material_edit", args=[material.pk])).status_code, 200)
        self.assertRedirects(self.upload(self.other_section), self.list_url)

    def test_guidance_and_anonymous_cannot_access_any_material_endpoint(self):
        material = self.create_material()
        urls = [self.list_url, self.upload_url,
                reverse("academic:material_edit", args=[material.pk]),
                reverse("academic:material_download", args=[material.pk])]
        self.client.force_login(self.guidance)
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_inactive_year_and_reassigned_sections_revoke_access(self):
        material = self.create_material()
        self.year.is_active = False
        self.year.save()
        self.assertNotContains(self.client.get(self.list_url), "Existing material")
        self.assertEqual(self.client.get(reverse("academic:material_download", args=[material.pk])).status_code, 404)
        self.assertIn("section", self.upload().context["form"].errors)
        self.year.is_active = True
        self.year.save()
        self.section.adviser = self.other
        self.section.save()
        self.assertEqual(self.client.get(reverse("academic:material_edit", args=[material.pk])).status_code, 404)

    def test_rejects_unsupported_spoofed_empty_and_oversized_files(self):
        for filename, content in [
            ("bad.html", b"<script>alert(1)</script>"),
            ("fake.pdf", b"this is not a pdf"),
            ("fake.docx", b"not a zip"),
            ("empty.pdf", b""),
            ("large.pdf", b"%PDF-" + b"x" * MAX_MATERIAL_SIZE),
        ]:
            with self.subTest(filename=filename):
                response = self.upload(filename=filename, content=content)
                self.assertIn("file", response.context["form"].errors)
        self.assertEqual(LearningMaterial.objects.count(), 0)

    def test_accepts_office_container_and_rejects_macro_container(self):
        def office(macro=False):
            output = BytesIO()
            with ZipFile(output, "w") as archive:
                archive.writestr("[Content_Types].xml", "<Types/>")
                archive.writestr("word/document.xml", "<document/>")
                if macro:
                    archive.writestr("word/vbaProject.bin", b"macro")
            return output.getvalue()
        self.assertIn("file", self.upload(filename="macro.docx", content=office(True)).context["form"].errors)
        self.assertRedirects(self.upload(filename="notes.docx", content=office()), self.list_url)

    def test_search_filter_and_pagination(self):
        self.create_material(title="Find algebra")
        self.create_material(title="History notes")
        response = self.client.get(self.list_url, {"q": "algebra", "section": self.section.pk})
        self.assertContains(response, "Find algebra")
        self.assertNotContains(response, "History notes")
        self.assertContains(response, "selected")
        for number in range(20):
            self.create_material(title=f"Resource {number}")
        response = self.client.get(self.list_url, {"page": 2})
        self.assertEqual(len(response.context["material_page"]), 2)
        self.assertEqual(self.client.get(self.list_url, {"section": "not-an-id"}).status_code, 404)

    def test_missing_file_is_404_and_public_media_url_is_unavailable(self):
        material = self.create_material()
        material.file.delete(save=False)
        self.assertEqual(self.client.get(reverse("academic:material_download", args=[material.pk])).status_code, 404)
        self.assertEqual(self.client.get("/media/learning_materials/resource.pdf").status_code, 404)

    def test_csrf_is_required_for_upload(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.teacher)
        self.assertEqual(client.post(self.upload_url, {"title": "Forged"}).status_code, 403)

    def test_download_and_list_reject_post(self):
        material = self.create_material()
        self.assertEqual(self.client.post(self.list_url).status_code, 405)
        self.assertEqual(self.client.post(reverse("academic:material_download", args=[material.pk])).status_code, 405)
