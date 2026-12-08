import json
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase
from ..early_warning.contract import load_contract
from ..early_warning.worker import score_features


class ModelWorkerBoundaryTests(SimpleTestCase):
    def setUp(self):
        self.features={'early_assessments_due':2,'early_submissions_completed':2,'early_completion_rate':1,
                       'days_since_last_submission':42,'early_on_time_completion_rate':1,'early_mean_submission_delay':-1,'early_submission_day_span':5}
        self.contract=load_contract()
        self.output={'status':'scored','training_dataset':'OULAD','research_only':True,'school_validated':False,'automatic_school_action':False,
                     'cutoff_day':56,'model_version':self.contract['model_version'],'uncalibrated_model_score':.2,
                     'research_threshold':self.contract['threshold'],'research_prediction':'success','reference_range_warnings':[]}

    def test_only_seven_features_are_sent_and_application_secrets_are_not_inherited(self):
        with patch('apps.academic.early_warning.worker.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(self.output))) as run:
            result=score_features(self.features)
        self.assertEqual(result,self.output)
        sent=json.loads(run.call_args.kwargs['input'])
        self.assertEqual(set(sent),{'cutoff_day','features'});self.assertEqual(sent['features'],self.features)
        for secret in ['DB_PASSWORD','DJANGO_SECRET_KEY','EMAIL_HOST_PASSWORD','PYTHONPATH']:
            self.assertNotIn(secret,run.call_args.kwargs['env'])
        self.assertIn('-I',run.call_args.args[0]);self.assertNotIn('shell',run.call_args.kwargs)

    def test_outside_reference_and_no_due_inputs_never_launch_worker(self):
        with patch('apps.academic.early_warning.worker.subprocess.run') as run:
            with self.assertRaises(ValueError):score_features({**self.features,'early_assessments_due':5,'early_submissions_completed':5})
            with self.assertRaises(ValueError):score_features({'early_assessments_due':0,'early_submissions_completed':0,'early_completion_rate':None,'days_since_last_submission':None,'early_on_time_completion_rate':None,'early_mean_submission_delay':None,'early_submission_day_span':None})
            run.assert_not_called()

    def test_timeout_malformed_or_mismatched_outputs_fail_closed(self):
        with patch('apps.academic.early_warning.worker.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',30)):
            with self.assertRaisesMessage(ValueError,'timed out'):score_features(self.features)
        for text in ['not JSON',json.dumps({**self.output,'research_threshold':.1}),json.dumps({**self.output,'research_only':False}),json.dumps({**self.output,'research_prediction':'non_success'})]:
            with patch('apps.academic.early_warning.worker.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=text)):
                with self.assertRaises(ValueError):score_features(self.features)
