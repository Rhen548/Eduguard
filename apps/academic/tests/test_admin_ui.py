from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import SchoolYear


class FormReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.references = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        self.references.extend(attrs.get("aria-describedby", "").split())


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class AdminInterfaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user(username="ui_admin", email="uiadmin@example.test", role="ADMIN")
        cls.teacher = get_user_model().objects.create_user(username="ui_teacher", role="TEACHER")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_each_admin_screen_has_one_correct_active_sidebar_link(self):
        for name, active in [("admin_accounts", "admin_accounts"), ("admin_account_create", "admin_accounts"),
                             ("admin_login_security", "admin_security"), ("admin_activity", "admin_activity"),
                             ("admin_reports", "reports")]:
            with self.subTest(page=name):
                response = self.client.get(reverse(f"academic:{name}"))
                self.assertEqual(response.context["active"], active)
                self.assertContains(response, 'class="nav-link active"', count=1)

    def test_admin_styles_do_not_load_for_teacher_or_login(self):
        response = self.client.get(reverse("academic:admin_accounts"))
        self.assertContains(response, "eduguard/css/admin.css")
        self.assertContains(response, 'class="admin-interface"')
        self.client.force_login(self.teacher)
        self.assertNotContains(self.client.get(reverse("academic:dashboard")), "eduguard/css/admin.css")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("academic:login")), "eduguard/css/admin.css")

    def test_invalid_form_has_linked_error_summary_and_valid_descriptions(self):
        response = self.client.post(reverse("academic:school_setup_add", args=["subjects"]), {"code": "", "name": ""})
        self.assertContains(response, "data-form-errors")
        self.assertContains(response, 'href="#id_name"')
        self.assertContains(response, 'id="id_name_error"')
        parser = FormReferences()
        parser.feed(response.content.decode())
        self.assertTrue(parser.references)
        self.assertTrue(all(reference in parser.ids for reference in parser.references))

    def test_account_form_help_and_error_descriptions_have_matching_ids(self):
        response = self.client.post(reverse("academic:admin_account_create"), {"username": "", "email": "invalid"})
        parser = FormReferences()
        parser.feed(response.content.decode())
        self.assertTrue(parser.references)
        self.assertTrue(all(reference in parser.ids for reference in parser.references))
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_setup_empty_state_uses_correct_colspan_and_specific_action(self):
        response = self.client.get(reverse("academic:school_setup", args=["subjects"]))
        self.assertContains(response, 'colspan="4"')
        self.assertContains(response, "Add subject")
        self.assertContains(response, 'aria-label="School setup sections"')

    def test_school_year_activation_has_confirmation_and_keeps_post_action(self):
        year = SchoolYear.objects.create(name="2027-2028")
        response = self.client.get(reverse("academic:school_setup", args=["school-years"]))
        self.assertContains(response, "data-confirm=")
        self.assertContains(response, f'action="{reverse("academic:activate_school_year", args=[year.pk])}"')
        self.assertFalse(SchoolYear.objects.get(pk=year.pk).is_active)

    def test_checkbox_labels_and_save_controls_remain_in_setup_form(self):
        response = self.client.get(reverse("academic:school_setup_add", args=["subjects"]))
        self.assertContains(response, 'class="admin-checkbox" for="id_is_active"')
        self.assertContains(response, 'name="is_active"')
        self.assertContains(response, 'type="submit">Save record')

    def test_schedule_form_errors_have_existing_description_targets(self):
        response = self.client.post(reverse("academic:lesson_schedule_create"), {"title": "", "deadline": "invalid"})
        parser = FormReferences()
        parser.feed(response.content.decode())
        self.assertTrue(parser.references)
        self.assertTrue(all(reference in parser.ids for reference in parser.references))
        self.assertContains(response, 'href="#id_deadline"')
        self.assertContains(response, 'id="id_teachers_error"')

    def test_lesson_upload_help_and_error_references_are_valid(self):
        for name in ["lesson_plan_upload", "material_upload", "requirement_create"]:
            for response in [self.client.get(reverse("academic:" + name)),
                             self.client.post(reverse("academic:" + name), {})]:
                parser = FormReferences()
                parser.feed(response.content.decode())
                self.assertTrue(all(reference in parser.ids for reference in parser.references))
                self.assertNotContains(response, 'for="id_schedule_version"')
