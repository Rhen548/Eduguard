from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..grade_services import grade_rows
from ..models import Gradebook, GradeEnrollment, GradeAssessment, GradeScore, SchoolYear, GradeLevel, ClassSection, Student, Subject, TeachingAssignment, GradingPeriod


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class GradeManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        cls.teacher=users.objects.create_user(username="grade_teacher",role="TEACHER")
        cls.other=users.objects.create_user(username="grade_other",role="TEACHER")
        cls.principal=users.objects.create_user(username="grade_principal",role="ADMIN")
        cls.ict=users.objects.create_user(username="grade_ict",role="ICT")
        cls.guidance=users.objects.create_user(username="grade_guidance",role="GUIDANCE")
        cls.year=SchoolYear.objects.create(name="2026-2027",is_active=True)
        cls.grade=GradeLevel.objects.create(name="Grade 7",level_order=7,department="JHS")
        cls.section=ClassSection.objects.create(name="One",school_year=cls.year,grade_level=cls.grade,adviser=cls.other)
        cls.subject=Subject.objects.create(code="MATH",name="Mathematics")
        cls.assignment=TeachingAssignment.objects.create(teacher=cls.teacher,subject=cls.subject,section=cls.section)
        cls.period=GradingPeriod.objects.create(name="Quarter 1",school_year=cls.year,order=1)
        cls.student=Student.objects.create(lrn="123456789001",first_name="Demo",last_name="Learner",section=cls.section)
        cls.second=Student.objects.create(lrn="123456789002",first_name="Second",last_name="Learner",section=cls.section)

    def setUp(self):self.client.force_login(self.teacher)

    def url(self,name,*args):return reverse("academic:"+name,args=args)

    def create(self,**values):
        return self.client.post(self.url("gradebook_create"),{"assignment":self.assignment.pk,"period":self.period.pk,"profile":"MATH_SCIENCE",**values})

    def book(self):
        self.assertEqual(self.create().status_code,302)
        return Gradebook.objects.get()

    def assessment(self,book,category="WW",maximum="40",**values):
        book.refresh_from_db()
        data={"title":"Test "+category,"category":category,"max_score":maximum,"assessment_date":str(timezone.localdate()),"due_date":str(timezone.localdate()),"version":book.version,**values}
        response=self.client.post(self.url("grade_assessment_create",book.pk),data)
        self.assertEqual(response.status_code,302,getattr(response,"context",None))
        return book.assessments.latest("pk")

    def scores(self,book,assessment,values,**overrides):
        book.refresh_from_db()
        data={"version":book.version,"reason":"Checked assessment papers."}
        for score in assessment.scores.select_related("enrollment__student"):
            data[f"score_{score.pk}"]=values.get(score.enrollment.student_id,"")
            data[f"submitted_{score.pk}"]=""
        data.update(overrides)
        return self.client.post(self.url("grade_score_entry",book.pk,assessment.pk),data)

    def test_create_snapshots_actual_roster_and_ignores_forged_owner(self):
        self.assertEqual(self.create(teacher=self.other.pk,section=9999).status_code,302)
        book=Gradebook.objects.get()
        self.assertEqual(book.teacher,self.teacher)
        self.assertEqual(book.section,self.section)
        self.assertEqual(book.enrollments.count(),2)
        self.assertFalse(GradeScore.objects.exists())

    def test_duplicate_gradebook_has_readable_conflict(self):
        self.book()
        response=self.create()
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(Gradebook.objects.count(),1)

    def test_adviser_without_subject_assignment_cannot_create_or_read_others_gradebook(self):
        book=self.book()
        self.client.force_login(self.other)
        self.assertTrue(self.create().context["form"].errors)
        self.assertEqual(self.client.get(self.url("gradebook_detail",book.pk)).status_code,404)

    def test_math_example_computes_87_and_blank_student_remains_incomplete(self):
        book=self.book()
        for category,maximum,score in [("WW","40","36"),("PT","50","45"),("QA","50","40")]:
            a=self.assessment(book,category,maximum)
            self.assertEqual(self.scores(book,a,{self.student.pk:score}).status_code,302)
        _,rows=grade_rows(book)
        result=next(r for r in rows if r["student"].pk==self.student.pk)
        self.assertEqual(result["initial_grade"],Decimal("87.00"))
        self.assertEqual([c["weighted"] for c in result["components"]],[Decimal("18.00"),Decimal("45.00"),Decimal("24.00")])
        self.assertFalse(next(r for r in rows if r["student"].pk==self.second.pk)["ready"])
        self.assertContains(self.client.get(self.url("grade_export",book.pk)),"87.00")

    def test_aggregation_uses_total_scores_over_total_maxima_not_average_percentages(self):
        book=self.book()
        for maximum,score in [("10","10"),("90","0")]:
            a=self.assessment(book,"WW",maximum);self.scores(book,a,{self.student.pk:score})
        _,rows=grade_rows(book)
        component=next(r for r in rows if r["student"].pk==self.student.pk)["components"][0]
        self.assertEqual(component["percentage"],Decimal("10.00"))
        self.assertEqual(component["weighted"],Decimal("2.00"))

    def test_all_profiles_and_zero_scores(self):
        book=self.book()
        for category in ["WW","PT","QA"]:
            a=self.assessment(book,category,"20");self.scores(book,a,{self.student.pk:"0"})
        for profile in ["LANGUAGE","MATH_SCIENCE","SKILLS"]:
            book.profile=profile
            _,rows=grade_rows(book)
            result=next(r for r in rows if r["student"].pk==self.student.pk)
            self.assertTrue(result["ready"])
            self.assertEqual(result["initial_grade"],Decimal("0.00"))

    def test_each_confirmed_weight_group_uses_its_own_weights(self):
        book=self.book()
        # Grades 1-3 retain subject-specific groups; Grades 4-10 have a shared override.
        book.section.grade_level.level_order=3
        book.section.grade_level.save(update_fields=['level_order'])
        for category,value in [("WW","80"),("PT","60"),("QA","90")]:
            a=self.assessment(book,category,"100");self.scores(book,a,{self.student.pk:value})
        for profile,expected in [("LANGUAGE","72.00"),("MATH_SCIENCE","74.00"),("SKILLS","70.00")]:
            book.profile=profile
            _,rows=grade_rows(book)
            self.assertEqual(next(r for r in rows if r["student"].pk==self.student.pk)["initial_grade"],Decimal(expected))

    def test_future_submission_and_wrong_assessment_path_cannot_change_scores(self):
        book=self.book();a=self.assessment(book)
        score=a.scores.get(enrollment__student=self.student)
        response=self.scores(book,a,{self.student.pk:"10"},**{f"submitted_{score.pk}":str(timezone.localdate()+timedelta(days=1))})
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(a.scores.exclude(raw_score=None).exists())
        self.assertEqual(self.client.post(self.url("grade_score_entry",book.pk,999999),{}).status_code,404)

    def test_raw_scores_must_be_finite_nonnegative_and_within_maximum(self):
        book=self.book();a=self.assessment(book,maximum="20")
        for raw in ["-1","21","NaN","Infinity","1.123"]:
            response=self.scores(book,a,{self.student.pk:raw})
            self.assertTrue(response.context["form"].errors)
            self.assertFalse(a.scores.exclude(raw_score=None).exists())

    def test_stale_score_page_cannot_overwrite_newer_scores(self):
        book=self.book();a=self.assessment(book,maximum="20");book.refresh_from_db();old_version=book.version
        self.scores(book,a,{self.student.pk:"18"})
        response=self.scores(book,a,{self.student.pk:"1"},version=old_version)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(a.scores.get(enrollment__student=self.student).raw_score,Decimal("18"))

    def test_partial_score_payload_is_rejected_without_clearing_other_students(self):
        book=self.book();a=self.assessment(book);book.refresh_from_db()
        response=self.client.post(self.url("grade_score_entry",book.pk,a.pk),{"version":book.version,"reason":"Incomplete payload"})
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertFalse(a.scores.exclude(raw_score=None).exists())

    def test_assessment_edit_cannot_lower_maximum_below_recorded_score(self):
        book=self.book();a=self.assessment(book,maximum="20");self.scores(book,a,{self.student.pk:"18"});book.refresh_from_db()
        data={"title":a.title,"category":a.category,"max_score":"10","assessment_date":str(a.assessment_date),"due_date":str(a.due_date),"version":book.version,"reason":"Correct maximum"}
        response=self.client.post(self.url("grade_assessment_edit",book.pk,a.pk),data)
        self.assertIn("max_score",response.context["form"].errors)
        a.refresh_from_db();self.assertEqual(a.max_score,20)

    def test_maximum_zero_and_invalid_dates_rejected(self):
        book=self.book()
        for data in [{"max_score":"0"},{"max_score":"-1"},{"assessment_date":str(timezone.localdate()),"due_date":str(timezone.localdate()-timedelta(days=1))}]:
            response=self.client.post(self.url("grade_assessment_create",book.pk),{"title":"Bad","category":"WW","max_score":"20","assessment_date":str(timezone.localdate()),"due_date":str(timezone.localdate()),"version":book.version,**data})
            self.assertTrue(response.context["form"].errors)
        self.assertFalse(GradeAssessment.objects.exists())

    def test_archived_or_revoked_subject_stops_writes_but_keeps_read_access(self):
        book=self.book();a=self.assessment(book)
        self.assignment.is_active=False;self.assignment.save()
        self.assertEqual(self.client.get(self.url("gradebook_detail",book.pk)).status_code,200)
        self.assertEqual(self.client.get(self.url("grade_assessment_create",book.pk)).status_code,403)
        self.assertEqual(self.scores(book,a,{self.student.pk:"10"}).status_code,403)
        response=self.client.get(self.url("grade_score_entry",book.pk,a.pk));self.assertTrue(response.context["readonly"])

    def test_principal_can_review_export_and_raw_scores_but_cannot_write(self):
        book=self.book();a=self.assessment(book)
        self.client.force_login(self.principal)
        for path in [self.url("grades"),self.url("gradebook_detail",book.pk),self.url("grade_export",book.pk),self.url("grade_score_entry",book.pk,a.pk)]:self.assertEqual(self.client.get(path).status_code,200)
        for path in [self.url("gradebook_create"),self.url("grade_assessment_create",book.pk),self.url("grade_student_add",book.pk),self.url("grade_weight_edit",book.pk),self.url("grade_score_entry",book.pk,a.pk)]:self.assertEqual(self.client.post(path,{}).status_code,403)

    def test_guidance_ict_and_anonymous_cannot_access_grade_endpoints(self):
        book=self.book();a=self.assessment(book)
        paths=[self.url("grades"),self.url("gradebook_detail",book.pk),self.url("grade_export",book.pk),self.url("grade_score_entry",book.pk,a.pk)]
        for actor in [self.guidance,self.ict]:
            self.client.force_login(actor)
            for path in paths:self.assertEqual(self.client.get(path).status_code,403)
        self.client.logout()
        for path in paths:self.assertEqual(self.client.get(path).status_code,302)

    def test_csrf_required_and_get_never_creates_grade_data(self):
        secure=Client(enforce_csrf_checks=True);secure.force_login(self.teacher)
        self.assertEqual(secure.post(self.url("gradebook_create"),{}).status_code,403)
        self.client.get(self.url("grades"));self.client.get(self.url("gradebook_create"))
        self.assertFalse(Gradebook.objects.exists())

    def test_roster_snapshot_survives_transfer_and_addition_creates_blank_score_rows(self):
        book=self.book();a=self.assessment(book)
        Student.objects.filter(pk=self.student.pk).update(section=None)
        self.assertTrue(book.enrollments.filter(student=self.student).exists())
        new=Student.objects.create(lrn="123456789009",first_name="New",last_name="Learner",section=self.section)
        book.refresh_from_db()
        self.assertEqual(self.client.post(self.url("grade_student_add",book.pk),{"student":new.pk,"version":book.version}).status_code,302)
        self.assertIsNone(a.scores.get(enrollment__student=new).raw_score)
        self.assertEqual(book.enrollments.count(),3)

    def test_weight_correction_preserves_raw_scores_and_is_audited(self):
        from ..models import GradeSubjectRule
        book=self.book();a=self.assessment(book);self.scores(book,a,{self.student.pk:"20"});book.refresh_from_db()
        GradeSubjectRule.objects.create(subject=self.subject,profile='LANGUAGE',updated_by=self.principal)
        self.assertEqual(self.client.post(self.url("grade_weight_edit",book.pk),{"profile":"LANGUAGE","version":book.version,"reason":"Subject is language group."}).status_code,302)
        book.refresh_from_db();self.assertEqual(book.profile,"LANGUAGE")
        self.assertEqual(a.scores.get(enrollment__student=self.student).raw_score,20)
        self.assertTrue(LogEntry.objects.filter(change_message__contains="Changed weight group").exists())

    def test_failed_audit_rolls_back_score_and_version(self):
        book=self.book();a=self.assessment(book);book.refresh_from_db();version=book.version
        with patch("apps.academic.grade_views._log",side_effect=IntegrityError("audit failure")):
            with self.assertRaises(IntegrityError):self.scores(book,a,{self.student.pk:"20"})
        self.assertFalse(a.scores.exclude(raw_score=None).exists())
        book.refresh_from_db();self.assertEqual(book.version,version)

    def test_database_constraints_prevent_duplicate_rosters_and_negative_scores(self):
        book=self.book();a=self.assessment(book)
        with self.assertRaises(IntegrityError),transaction.atomic():GradeEnrollment.objects.create(gradebook=book,student=self.student)
        with self.assertRaises(IntegrityError),transaction.atomic():a.scores.filter(enrollment__student=self.student).update(raw_score=-1)

    def test_period_and_section_cannot_reassign_saved_gradebooks(self):
        from ..school_admin_forms import GradingPeriodForm,SectionForm
        book=self.book();old=SchoolYear.objects.create(name="2025-2026")
        form=GradingPeriodForm(instance=self.period,data={"name":self.period.name,"order":1,"school_year":old.pk})
        self.assertFalse(form.is_valid());self.assertIn("school_year",form.errors)
        form=SectionForm(instance=self.section,data={"name":self.section.name,"grade_level":self.grade.pk,"school_year":old.pk})
        self.assertFalse(form.is_valid());self.assertIn("school_year",form.errors)
