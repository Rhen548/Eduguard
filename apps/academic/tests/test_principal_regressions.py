"""Principal regressions: filter isolation, audit rendering and verified exports."""
from unittest.mock import patch
from django.contrib.admin.models import LogEntry,CHANGE
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase,override_settings
from django.urls import reverse
from . import test_model_integration as fixtures
from ..models import EarlyWarningModelPrediction,EarlyWarningSourceState,Gradebook
from ..early_warning.automation import run_book


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,EARLY_WARNING_INTEGRATION_ENABLED=True,SMS_AUTO_SEND=False)
class PrincipalRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):fixtures.ModelIntegrationTests.setUpTestData.__func__(cls)

    def setUp(self):self.client.force_login(self.principal)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def predictions(self):
        with patch('apps.academic.early_warning.worker.score_features',side_effect=lambda features:fixtures.ModelIntegrationTests.fake_score(self,features)):
            return run_book(self.principal,self.book.pk,replay=True)
    def corrupt(self,model,field,value,pk):
        quote=connection.ops.quote_name
        with connection.cursor() as cursor:
            cursor.execute('UPDATE '+quote(model._meta.db_table)+' SET '+quote(field)+'=%s WHERE id=%s',[value,pk])

    def test_invalid_class_filter_cannot_fall_back_to_all_saved_predictions(self):
        self.predictions()
        self.assertEqual(len(self.client.get(self.url('early_warning')).context['results']),3)
        for value in ['not-a-number','999999']:
            response=self.client.get(self.url('early_warning'),{'book':value})
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.context['form'].errors)
            self.assertEqual(response.context['results'],[])
            self.assertIsNone(response.context['selected'])
        valid=self.client.get(self.url('early_warning'),{'book':self.book.pk})
        self.assertEqual(len(valid.context['results']),3)

    def test_invalid_export_class_does_not_produce_an_unfiltered_report(self):
        self.predictions()
        for value in ['not-a-number','999999']:
            self.assertEqual(self.client.get(self.url('early_warning_export'),{'book':value}).status_code,404)

    def test_changed_prediction_is_held_for_review_instead_of_crashing_export(self):
        prediction=self.predictions()[0]
        self.corrupt(EarlyWarningModelPrediction,'model_score',.99,prediction.pk)
        response=self.client.get(self.url('early_warning'))
        self.assertEqual(len(response.context['results']),2)
        self.assertEqual(response.context['unverified_results'],1)
        self.assertContains(response,'could not be verified')
        exported=self.client.get(self.url('early_warning_export'))
        self.assertEqual(exported.status_code,409)
        self.assertNotIn('attachment',exported.get('Content-Disposition',''))
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3)

    def test_changed_source_blocks_the_report_even_when_prediction_seals_match(self):
        prediction=self.predictions()[0]
        self.corrupt(EarlyWarningSourceState,'payload_hash','0'*64,prediction.snapshot.source_state_id)
        overview=self.client.get(self.url('early_warning'))
        self.assertEqual(overview.context['unverified_results'],3)
        self.assertEqual(overview.context['results'],[])
        self.assertEqual(self.client.get(self.url('early_warning_export')).status_code,409)
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3)

    def test_audit_display_preserves_complete_escaped_message_and_existing_actions(self):
        message='Updated <script>alert(1)</script> record. Source: https://school.example/'+('calendar/'*80)
        entry=LogEntry.objects.create(user=self.principal,content_type=ContentType.objects.get_for_model(Gradebook),object_id=str(self.book.pk),
            object_repr='<img src=x onerror=alert(1)>',action_flag=CHANGE,change_message=message)
        response=self.client.get(self.url('dashboard'))
        self.assertEqual(response.status_code,200)
        displayed=next(row for row in response.context['principal_activity_rows'] if row['entry'].pk==entry.pk)
        self.assertEqual(displayed['message'],message)
        self.assertEqual(displayed['account'],self.principal.username)
        self.assertContains(response,'&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(response,'<img src=x onerror=alert(1)>')
        for name in ['principal_administrators','admin_activity','advanced_administration']:
            self.assertContains(response,self.url(name))
        entry.refresh_from_db();self.assertEqual(entry.change_message,message)
        self.client.force_login(self.ict)
        other=self.client.get(self.url('dashboard'))
        self.assertNotContains(other,'principal_dashboard.css')
        self.assertNotContains(other,'pd-oversight-strip')
