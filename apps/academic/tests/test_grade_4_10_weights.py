from datetime import date
from decimal import Decimal
from io import StringIO
from django.test import TestCase
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.urls import reverse
import json
from ..models import (SchoolYear, GradeLevel, ClassSection, Subject, GradePolicy,
                     GradingPeriod, Gradebook, Student, GradeEnrollment, GradeAssessment, GradeScore, GradeResult, TeachingAssignment)
from ..grade_services import scoped_policy, book_weights, grade_rows, save_results, WEIGHTS


class ScopedWeightsTests(TestCase):
    def setUp(self):
        self.actor=get_user_model().objects.create_user(username='scope_principal',role='ADMIN')
        self.teacher=get_user_model().objects.create_user(username='scope_teacher',role='TEACHER')
        self.year=SchoolYear.objects.create(name='Scope year',is_active=True)
        self.period=GradingPeriod.objects.create(name='Quarter 1',order=1,school_year=self.year)
        self.old=GradePolicy.objects.create(name='Legacy scope fixture',weights={k:list(v) for k,v in WEIGHTS.items()},transmutation=[])
        self.counter=0

    def book(self, grade, profile='MATH_SCIENCE', finalized=False):
        self.counter+=1
        level,_=GradeLevel.objects.get_or_create(name=f'Grade {grade}',defaults={'level_order':grade,'department':'JHS' if grade>=7 else 'ELEMENTARY'})
        section=ClassSection.objects.create(name=f'Scope {self.counter}',school_year=self.year,grade_level=level)
        subject=Subject.objects.create(code=f'SCOPE{self.counter}',name='Subject')
        return Gradebook.objects.create(teacher=self.teacher,section=section,subject=subject,period=self.period,
                                       profile=profile,policy=self.old,is_finalized=finalized)

    def test_scope_boundaries_and_every_subject_group(self):
        version=scoped_policy(self.old)
        for grade in [3,4,7,10,11]:
            for profile in WEIGHTS:
                book=self.book(grade,profile);book.policy=version
                expected=(20,50,30) if 4<=grade<=10 else WEIGHTS[profile]
                self.assertEqual(book_weights(book),tuple(Decimal(v) for v in expected))
        self.old.refresh_from_db()
        self.assertNotIn('GRADE_4_10',self.old.weights)

    def test_sample_computation_and_missing_scores(self):
        book=self.book(7);book.policy=scoped_policy(self.old);book.save()
        student=Student.objects.create(lrn='123456789987',first_name='Scope',last_name='Learner',section=book.section)
        enrollment=GradeEnrollment.objects.create(gradebook=book,student=student)
        for category,maximum,score in [('WW',20,18),('PT',50,45),('QA',50,40)]:
            a=GradeAssessment.objects.create(gradebook=book,title=category,category=category,max_score=maximum,
                assessment_date=date(2026,1,1),due_date=date(2026,1,1))
            GradeScore.objects.create(assessment=a,enrollment=enrollment,raw_score=score)
        _,rows=grade_rows(book)
        self.assertEqual(rows[0]['initial_grade'],Decimal('87.00'))
        self.assertEqual(rows[0]['components'][2]['label'],'Examination')
        self.assertIsNone(rows[0]['quarterly_grade'])
        GradeScore.objects.filter(enrollment=enrollment,assessment__category='QA').update(raw_score=None)
        self.assertIsNone(grade_rows(book)[1][0]['initial_grade'])

    def editable_record(self, scoped=True):
        book=self.book(7)
        if scoped:
            book.policy=scoped_policy(self.old);book.save()
        TeachingAssignment.objects.create(teacher=self.teacher,subject=book.subject,section=book.section)
        student=Student.objects.create(lrn='123456789985',first_name='Regression',last_name='Learner',section=book.section)
        enrollment=GradeEnrollment.objects.create(gradebook=book,student=student)
        scores=[]
        for category,maximum in [('WW',20),('PT',50),('QA',50)]:
            assessment=GradeAssessment.objects.create(gradebook=book,title=category,category=category,
                max_score=maximum,assessment_date=date(2026,1,1),due_date=date(2026,1,1))
            scores.append(GradeScore.objects.create(assessment=assessment,enrollment=enrollment))
        self.client.force_login(self.teacher)
        return book,enrollment,scores

    def test_subject_correction_form_displays_applied_weights_not_legacy_choice_labels(self):
        book,_,_=self.editable_record()
        response=self.client.get(reverse('academic:grade_weight_edit',args=[book.pk]))
        self.assertContains(response,'Written Work 20%')
        self.assertContains(response,'Performance Tasks 50%')
        self.assertContains(response,'Examination 30%')
        self.assertNotContains(response,'Math / Science - 40 / 40 / 20')
        self.assertNotIn('KINDER',dict(response.context['form'].fields['profile'].choices))

    def test_historical_form_describes_its_retained_policy(self):
        book,_,_=self.editable_record(scoped=False)
        response=self.client.get(reverse('academic:grade_assessment_create',args=[book.pk]))
        self.assertContains(response,'Written Work 40%')
        self.assertContains(response,'Performance Tasks 40%')
        self.assertContains(response,'Quarterly Assessment 20%')
        self.assertEqual(book.policy_id,self.old.pk)

    def test_scoped_save_tabs_and_principal_review_share_results(self):
        book,enrollment,scores=self.editable_record()
        payload={'version':book.version,'reason':'Regression: checked original assessments',
                 'changes':[{'id':score.pk,'value':str(value)} for score,value in zip(scores,[18,45,40])]}
        response=self.client.post(reverse('academic:grade_record_save',args=[book.pk]),json.dumps(payload),content_type='application/json')
        self.assertEqual(response.status_code,200)
        book.refresh_from_db()
        stored=GradeResult.objects.get(enrollment=enrollment)
        self.assertEqual(stored.initial_grade,Decimal('87.00'))
        self.assertIsNone(stored.quarterly_grade)
        raw=list(GradeScore.objects.filter(enrollment=enrollment).order_by('pk').values_list('pk','raw_score'))
        for user in [self.teacher,self.actor]:
            self.client.force_login(user)
            for tab in ['recording','computation','reports']:
                response=self.client.get(reverse('academic:gradebook_detail',args=[book.pk]),{'tab':tab})
                self.assertContains(response,'87.00')
                self.assertContains(response,'Policy pending')
            self.assertContains(self.client.get(reverse('academic:grade_export',args=[book.pk])),'87.00')
        denied=self.client.post(reverse('academic:grade_record_save',args=[book.pk]),json.dumps({**payload,'version':book.version}),content_type='application/json')
        self.assertEqual(denied.status_code,403)
        self.assertEqual(list(GradeScore.objects.filter(enrollment=enrollment).order_by('pk').values_list('pk','raw_score')),raw)
        self.assertEqual(GradeResult.objects.get(enrollment=enrollment).book_version,book.version)

    def test_legacy_policy_cannot_silently_replace_confirmed_scoped_weights(self):
        book,_,_=self.editable_record()
        original_policy=book.policy_id
        response=self.client.post(reverse('academic:grade_policy',args=[book.pk]),
            {'version':book.version,'policy':self.old.pk,'reason':'Attempt incompatible version'})
        self.assertEqual(response.status_code,200)
        self.assertIn('policy',response.context['form'].errors)
        book.refresh_from_db()
        self.assertEqual(book.policy_id,original_policy)
        self.assertEqual(book.version,1)

    def test_command_preserves_finalized_and_outside_scope_and_is_idempotent(self):
        live=self.book(7);final=self.book(7,finalized=True);lower=self.book(3)
        oldpolicy=final.policy_id
        student=Student.objects.create(lrn='123456789986',first_name='Final',last_name='Learner',section=final.section)
        enrollment=GradeEnrollment.objects.create(gradebook=final,student=student)
        for category,maximum,value in [('WW',20,18),('PT',50,45),('QA',50,40)]:
            assessment=GradeAssessment.objects.create(gradebook=final,title=category,category=category,
                max_score=maximum,assessment_date=date(2026,1,1),due_date=date(2026,1,1))
            GradeScore.objects.create(assessment=assessment,enrollment=enrollment,raw_score=value)
        save_results(final)
        before_result=GradeResult.objects.filter(enrollment=enrollment).values().get()
        before_scores=list(GradeScore.objects.filter(enrollment=enrollment).values())
        call_command('apply_grade_4_10_weights',apply=True,stdout=StringIO())
        live.refresh_from_db();final.refresh_from_db();lower.refresh_from_db()
        self.assertEqual(book_weights(live),(Decimal(20),Decimal(50),Decimal(30)))
        self.assertEqual(final.policy_id,oldpolicy);self.assertEqual(final.version,1)
        self.assertEqual(lower.policy_id,oldpolicy)
        self.assertEqual(GradeResult.objects.filter(enrollment=enrollment).values().get(),before_result)
        self.assertEqual(list(GradeScore.objects.filter(enrollment=enrollment).values()),before_scores)
        self.assertEqual(grade_rows(final)[1][0]['initial_grade'],Decimal('88.00'))
        version=live.version;policy_count=GradePolicy.objects.count()
        call_command('apply_grade_4_10_weights',apply=True,stdout=StringIO())
        live.refresh_from_db()
        self.assertEqual(live.version,version);self.assertEqual(GradePolicy.objects.count(),policy_count)
