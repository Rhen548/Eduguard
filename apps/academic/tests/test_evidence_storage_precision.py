"""MySQL JSON rendering regressions without live SMS or production data writes."""
import copy,json,math
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection,models
from django.test import TestCase,override_settings
from ..models import GradeLevel,EarlyWarningModelPrediction,SmsNotification
from ..early_warning.research_services import prepare,analyze
from ..early_warning.research_contract import contract
from ..early_warning.integrity import json_score_matches
from ..early_warning.notification_rules import notification_issue
from ..sms_services import dispatch,GatewayReceipt

SCORE=0.9682754911201339
MYSQL_SCORE=0.968275491120134


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,EARLY_WARNING_INTEGRATION_ENABLED=True,
    SMS_AUTO_SEND=False,SMS_EARLY_WARNING_AUTO_SEND=False,SMS_MODE='test',SMS_TEST_NUMBER='+639170000001')
class EvidenceStoragePrecisionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.principal=get_user_model().objects.create_user(username='precision_principal',role='ADMIN')
        cls.teacher=get_user_model().objects.create_user(username='precision_teacher',role='TEACHER')
        GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.book=prepare(cls.principal,cls.teacher)
        cls.book.enrollments.exclude(student__first_name='Basil').update(is_active=False)
        with patch('apps.academic.early_warning.research_services.score',side_effect=cls.output):
            cls.prediction=analyze(cls.principal,cls.book.pk)[0]
    @staticmethod
    def output(features):
        spec=contract()
        return {'status':'scored','training_dataset':'UCI Student Performance','model_version':spec['model_version'],
            'uncalibrated_model_score':SCORE,'research_threshold':spec['threshold'],'research_prediction':'non_success',
            'research_only':True,'school_validated':False,'automatic_school_action':False}
    def rewrite_output(self,output):
        with connection.cursor() as cursor:
            cursor.execute('UPDATE academic_earlywarningmodelprediction SET output=%s WHERE id=%s',[json.dumps(output),self.prediction.pk])
        return EarlyWarningModelPrediction.objects.get(pk=self.prediction.pk)
    def roundtrip(self):
        output=copy.deepcopy(self.prediction.output);output['uncalibrated_model_score']=MYSQL_SCORE
        return self.rewrite_output(output)
    def test_binary64_equivalence_is_strictly_bounded(self):
        self.assertTrue(json_score_matches(SCORE,MYSQL_SCORE))
        for value in [True,None,'0.968275491120134',float('nan'),float('inf'),-1,2,SCORE+1e-10]:
            self.assertFalse(json_score_matches(SCORE,value))
    def test_old_mysql_json_roundtrip_reproduces_original_seal(self):
        value=self.roundtrip()
        self.assertTrue(value.verify_integrity());value.clean()
        self.assertIsNone(notification_issue(value))
    def test_json_roundtrip_can_send_once_without_duplicate_alert(self):
        value=self.roundtrip();item=SmsNotification.objects.get(prediction=value)
        class Gateway:
            name='Isolated';supports_status_tracking=False
            def configuration_errors(self):return []
            def send(self,recipient,body):return GatewayReceipt('',recipient,'ACCEPTED','PhoneAccepted',False)
        with override_settings(SMS_GATEWAY=Gateway()):
            self.assertEqual(dispatch(item.pk).status,'ACCEPTED')
            self.assertEqual(dispatch(item.pk).attempts,1)
    def test_material_json_score_tampering_still_fails(self):
        output=copy.deepcopy(self.prediction.output);output['uncalibrated_model_score']=.8
        with self.assertRaises(ValidationError):self.rewrite_output(output).verify_integrity()
    def test_authoritative_score_column_tampering_still_fails(self):
        with connection.cursor() as cursor:
            cursor.execute('UPDATE academic_earlywarningmodelprediction SET model_score=%s WHERE id=%s',[MYSQL_SCORE,self.prediction.pk])
        # Even a one-ULP change in the signed column must not be normalized away.
        with self.assertRaises(ValidationError):EarlyWarningModelPrediction.objects.get(pk=self.prediction.pk).verify_integrity()
    def test_other_output_fields_cannot_be_repaired_as_float_rounding(self):
        output=copy.deepcopy(self.prediction.output);output['uncalibrated_model_score']=MYSQL_SCORE;output['school_validated']=True
        with self.assertRaises(ValidationError):self.rewrite_output(output).verify_integrity()
    def test_output_and_result_validation_reject_material_difference(self):
        value=copy.deepcopy(self.prediction);value.output['uncalibrated_model_score']=.8
        with self.assertRaises(ValidationError):value.clean()
    def test_new_evidence_is_sealed_after_database_serialization(self):
        original=models.Model.save
        def mysql_write(instance,*args,**kwargs):
            adding=instance._state.adding
            result=original(instance,*args,**kwargs)
            if adding and isinstance(instance,EarlyWarningModelPrediction):
                output=copy.deepcopy(instance.output);output['uncalibrated_model_score']=MYSQL_SCORE
                with connection.cursor() as cursor:
                    cursor.execute('UPDATE academic_earlywarningmodelprediction SET output=%s WHERE id=%s',[json.dumps(output),instance.pk])
            return result
        book=prepare(self.principal,self.teacher)
        with patch.object(models.Model,'save',mysql_write),patch('apps.academic.early_warning.research_services.score',side_effect=self.output):
            predictions=analyze(self.principal,book.pk)
        for value in predictions:
            value.refresh_from_db();self.assertTrue(value.verify_integrity());value.clean()
            self.assertEqual(value.output['uncalibrated_model_score'],MYSQL_SCORE)
