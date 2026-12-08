"""Presentation choices stay clear without erasing academic/notification history."""
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from django.urls import reverse
from ..models import GradeLevel,Gradebook,EarlyWarningModelPrediction,SmsNotification,AttendanceDayReview
from ..early_warning.research_services import prepare


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False)
class PresentationSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        cls.principal=users.objects.create_user(username='selection_principal',role='ADMIN')
        cls.teacher=users.objects.create_user(username='juan01',role='TEACHER')
        cls.other=users.objects.create_user(username='selection_other',role='TEACHER')
        GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.old=prepare(cls.principal,cls.teacher)
        cls.current=prepare(cls.principal,cls.teacher)
    def setUp(self):self.client.force_login(self.principal)
    def url(self):return reverse('academic:early_warning')
    def options(self,response):return list(response.context['form'].fields['book'].queryset.values_list('pk',flat=True))
    def test_default_has_only_latest_current_period_and_auto_selects_it(self):
        response=self.client.get(self.url())
        self.assertEqual(self.options(response),[self.current.pk])
        self.assertEqual(response.context['selected'].pk,self.current.pk)
        self.assertEqual(response.context['report']['ready_count'],3)
        self.assertIsNone(response.context['form'].fields['book'].empty_label)
        self.assertNotContains(response,'Open test records')
        self.assertContains(response,'Previous records')
    def test_history_retains_both_periods_and_old_presentations(self):
        response=self.client.get(self.url(),{'history':'1'})
        self.assertEqual(set(self.options(response)),set(Gradebook.objects.values_list('pk',flat=True)))
        self.assertContains(response,'Current presentation')
        self.assertContains(response,'name="history" value="1"')
        self.assertContains(response,'Open test records')
    def test_existing_bookmark_still_opens_old_record(self):
        response=self.client.get(self.url(),{'book':self.old.pk})
        self.assertEqual(response.context['selected'].pk,self.old.pk)
        self.assertTrue(response.context['history_mode'])
        self.assertContains(response,self.old.subject.name)
    def test_choice_label_is_short_and_names_the_section_period_and_subject(self):
        response=self.client.get(self.url())
        field=response.context['form'].fields['book'];label=field.label_from_instance(self.current)
        self.assertEqual(label,f'{self.current.section.name} · Research Period 2 · {self.current.subject.name}')
        self.assertLess(len(label),100)
    def test_teacher_default_is_scoped_even_if_another_teacher_has_newer_class(self):
        foreign=prepare(self.principal,self.other)
        self.client.force_login(self.teacher)
        response=self.client.get(self.url())
        self.assertEqual(self.options(response),[self.current.pk])
        self.assertEqual(response.context['selected'].pk,self.current.pk)
        self.assertNotContains(response,foreign.subject.name)
        response=self.client.get(self.url(),{'history':'1'})
        self.assertNotIn(foreign.pk,self.options(response))
    def test_foreign_or_invalid_selection_does_not_expose_results(self):
        foreign=prepare(self.principal,self.other)
        self.client.force_login(self.teacher)
        for value in [foreign.pk,'invalid','9'*100]:
            response=self.client.get(self.url(),{'book':value})
            self.assertIsNone(response.context['selected'])
            self.assertEqual(response.context['results'],[])
            self.assertTrue(response.context['form'].errors)
    def test_get_navigation_never_runs_analysis_or_sends_sms(self):
        before=(Gradebook.objects.count(),AttendanceDayReview.objects.count(),EarlyWarningModelPrediction.objects.count(),SmsNotification.objects.count())
        for query in [{},{'book':self.current.pk},{'history':'1'},{'book':self.old.pk}]:
            self.assertEqual(self.client.get(self.url(),query).status_code,200)
        self.assertEqual(before,(Gradebook.objects.count(),AttendanceDayReview.objects.count(),EarlyWarningModelPrediction.objects.count(),SmsNotification.objects.count()))
    def test_new_preparation_redirects_to_auto_selected_current_period(self):
        response=self.client.post(reverse('academic:research_presentation_prepare'),{'confirm':'on'},follow=True)
        new=Gradebook.objects.order_by('-pk').first()
        self.assertEqual(self.options(response),[new.pk])
        self.assertEqual(response.context['selected'].pk,new.pk)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists())
        self.assertFalse(SmsNotification.objects.exists())
