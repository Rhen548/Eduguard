"""Role boundaries tested without database connections or migrations."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser
from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase
from django.http import HttpResponse

from .. import views
from ..access import teacher_section_access


class RoleAccessTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory(HTTP_HOST="localhost")

    def request(self, role, method="get"):
        request = getattr(self.factory, method)("/")
        request.user = SimpleNamespace(
            role=role, is_superuser=False, is_authenticated=True,
            username="staff", get_full_name=lambda: "School Staff",
        )
        return request

    def test_guidance_attendance_is_read_only(self):
        request=self.request('GUIDANCE')
        with patch('apps.academic.guidance_attendance.guidance_attendance',return_value=HttpResponse('Assigned attendance')) as view:
            self.assertContains(views.attendance(request),'Assigned attendance')
        view.assert_called_once_with(request)

    def test_principal_attendance_uses_connected_monitoring(self):
        request = self.request("ADMIN")
        with patch("apps.academic.principal_attendance.principal_attendance", return_value=HttpResponse("Principal attendance monitoring")) as view:
            self.assertContains(views.attendance(request), "Principal attendance monitoring")
        view.assert_called_once_with(request)

    def test_teacher_attendance_uses_connected_workspace(self):
        request = self.request("TEACHER")
        with patch("apps.academic.attendance_views.teacher_attendance", return_value=HttpResponse("Teacher QR workspace")) as view:
            self.assertContains(views.attendance(request), "Teacher QR workspace")
        view.assert_called_once_with(request)

    def test_attendance_and_interventions_reject_writes(self):
        for view in (views.attendance, views.interventions):
            for role in ("GUIDANCE", "TEACHER", "ADMIN"):
                with self.subTest(view=view.__name__, role=role):
                    self.assertEqual(view(self.request(role, "post")).status_code, 405)

    def test_teacher_interventions_use_scoped_saved_cases(self):
        with patch('apps.academic.intervention_views.visible_cases', return_value=[]) as selector:
            request = self.request("TEACHER")
            response = views.interventions(request)
        selector.assert_called_once_with(request.user)
        self.assertContains(response, "No academic referrals in your authorized scope")
        self.assertNotContains(response, "Jacob Bautista")
        self.assertNotContains(response, "Initial assessment requested")
        self.assertNotContains(response, "Guidance counseling")

    def test_teacher_without_assignments_has_no_sample_fallback(self):
        with patch('apps.academic.intervention_views.visible_cases', return_value=[]):
            response = views.interventions(self.request("TEACHER"))
        self.assertContains(response, "No academic referrals in your authorized scope")
        self.assertNotContains(response, "Jacob Bautista")

    def test_guidance_uses_saved_referrals_without_sample_fallback(self):
        with patch('apps.academic.intervention_views.visible_cases', return_value=[]) as selector:
            request=self.request('GUIDANCE');response=views.interventions(request)
        selector.assert_called_once_with(request.user)
        self.assertContains(response,'No academic referrals in your authorized scope')
        self.assertNotContains(response,'Jacob Bautista')

    def test_anonymous_and_unknown_roles_cannot_access_pages(self):
        for view in (views.attendance, views.interventions):
            request = self.factory.get("/")
            request.user = AnonymousUser()
            self.assertEqual(view(request).status_code, 302)
            self.assertEqual(view(self.request("UNKNOWN")).status_code, 403)

    def test_teacher_selector_filters_by_active_year_and_adviser(self):
        with patch.object(views.SchoolYear, "objects") as years, patch.object(views.Student, "objects") as students:
            year = years.filter.return_value.first.return_value
            queryset = MagicMock()
            students.select_related.return_value = queryset
            queryset.filter.return_value = queryset
            user = get_user_model()(pk=1, username="teacher", role="TEACHER")
            active_year, _ = views.visible_students(user)
            self.assertEqual(active_year, year)
            queryset.filter.assert_any_call(section__school_year=year)
            queryset.filter.assert_any_call(teacher_section_access(user, "section__"))

    def test_no_active_year_returns_no_students(self):
        with patch.object(views.SchoolYear, "objects") as years, patch.object(views.Student, "objects") as students:
            years.filter.return_value.first.return_value = None
            views.visible_students(self.request("TEACHER").user)
            students.select_related.return_value.none.assert_called_once()
