import csv
import json
from decimal import Decimal
from urllib.parse import urlencode
from django import forms
from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_safe, require_http_methods
from .models import Gradebook, GradeScore, GradePolicy, GradeSubjectRule, GradeResult, GradingPeriod, Student
from .grade_forms import RecordFilter, RemovalForm, PolicyForm, SubjectRuleForm, AdoptPolicyForm
from .grade_services import visible_gradebooks, can_encode, grade_rows, book_weights, teaching_choices, save_results, WEIGHTS, DEFAULT_POLICY_WEIGHTS, assessment_categories, GRADE_4_10_KEY, is_grade_4_10
from .grade_views import styled, form_page, changed
from .school_admin_views import _log
from .requirement_views import _csv_cell
from .views import _page, authorized_page, user_role
from .submission_tracking import parse_submission, submission_values, apply_submission, SUBMISSION_WRITE_FIELDS, SUBMISSION_FIELDS


def period_report(user,book):
    """Use the selected quarter's saved roster and the existing versioned results."""
    if book.profile == 'KINDER':
        from .kindergarten import progress_history
        return progress_history(user, book)
    periods=list(GradingPeriod.objects.filter(school_year=book.section.school_year,grading_scheme=book.period.grading_scheme,order__gte=1,order__lte=4).order_by('order'))
    results=GradeResult.objects.filter(enrollment__gradebook__in=visible_gradebooks(user).filter(section=book.section,subject=book.subject,period__grading_scheme=book.period.grading_scheme),enrollment__is_active=True).select_related('enrollment__gradebook','enrollment__student')
    lookup={}
    for result in results:
        source=result.enrollment.gradebook
        if result.book_version!=source.version:continue
        status='Finalized' if source.is_finalized else 'Incomplete' if result.remarks.startswith('Incomplete') else 'Policy pending' if source.profile!='KINDER' and result.quarterly_grade is None else 'Computed - provisional'
        lookup[(result.enrollment.student_id,source.period_id)]={'grade':result.quarterly_grade,'initial':result.initial_grade,'status':status,'remarks':result.remarks}
    rows=[]
    for enrollment in book.enrollments.filter(is_active=True).select_related('student'):
        rows.append({'student':enrollment.student,'cells':[lookup.get((enrollment.student_id,p.pk),{'grade':None,'initial':None,'status':'No saved result','remarks':'Not a failing grade'}) for p in periods]})
    return periods,rows


@authorized_page('grades')
@require_http_methods(['GET','POST'])
def finalize_record(request,pk):
    with transaction.atomic():
        if request.method=='POST':get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if not can_encode(request.user,book,ignore_finalized=True):return HttpResponseForbidden('Only the assigned Teacher can finalize or reopen this record.')
        reopening=book.is_finalized
        form=RemovalForm(request.POST if request.method=='POST' else None,initial={'version':book.version})
        form.fields['confirm'].label='I confirm that this record should be reopened for corrections.' if reopening else 'I have reviewed all results and confirm finalization under the applied school policy.'
        if request.method=='POST' and form.is_valid():
            if form.cleaned_data['version']!=book.version:form.add_error(None,'This record changed. Reload before continuing.')
            else:
                _,rows=grade_rows(book)
                complete=bool(rows) and all(row['remarks']=='Descriptive assessment' if book.profile=='KINDER' else row['ready'] and row['quarterly_grade'] is not None for row in rows)
                if not reopening and not complete:form.add_error(None,'Cannot finalize: complete all student assessments and apply the confirmed transmutation policy first. Kindergarten requires complete descriptive observations.')
                else:
                    book.is_finalized=not reopening
                    book.finalized_at=None if reopening else timezone.now()
                    book.finalized_by=None if reopening else request.user
                    book.version+=1;book.save(update_fields=['is_finalized','finalized_at','finalized_by','version']);save_results(book,actor=request.user)
                    _log(request,book,message=f'{"Reopened" if reopening else "Finalized"} gradebook. Reason: {form.cleaned_data["reason"]}')
                    return redirect(reverse('academic:gradebook_detail',args=[pk])+'?tab=reports')
    return form_page(request,form,'Reopen Class Record' if reopening else 'Finalize Class Record',book)


@authorized_page('grades')
@require_safe
def finalized_history(request,student_pk):
    from .grade_services import academic_history
    get_object_or_404(Student.objects.filter(grade_enrollments__gradebook__in=visible_gradebooks(request.user)).distinct(),pk=student_pk)
    return JsonResponse({'student_id':student_pk,'records':academic_history(request.user,student_pk,finalized_only=True)})


def workspace(request, book_pk=None):
    book=get_object_or_404(visible_gradebooks(request.user),pk=book_pk) if book_pk else None
    initial={} if not book else dict(school_year=book.section.school_year_id,grade=book.section.grade_level_id,section=book.section_id,subject=book.subject_id,period=book.period_id)
    filter_keys=('school_year','grade','section','subject','period')
    if book and 'load' not in request.GET and any(key in request.GET and str(request.GET[key])!=str(initial[key]) for key in filter_keys):
        # Never show an old roster beneath a different or incomplete selection.
        # Keep the selected values, but require Load Record for the new record.
        book=None
    initial.update({key:request.GET[key] for key in filter_keys if key in request.GET})
    tab=request.GET.get('tab','recording')
    if tab not in ('recording','assessments','computation','reports'):tab='recording'
    filters=RecordFilter(request.GET if 'load' in request.GET else None,initial=initial,user=request.user)
    assignment=None
    if filters.is_bound and filters.is_valid():
        data=filters.cleaned_data
        book=visible_gradebooks(request.user).filter(section=data['section'],subject=data['subject'],period=data['period']).first()
        if book:
            target=reverse('academic:gradebook_detail',args=[book.pk])
            params={'tab':tab} if tab!='recording' else {}
            if request.GET.get('saved')=='1':params['saved']='1'
            if request.GET.get('page'):params['page']=request.GET['page']
            for key in ('component','student','q'):
                if request.GET.get(key):params[key]=request.GET[key]
            return redirect(target+('?' + urlencode(params) if params else ''))
        current_period=data['period'].grading_scheme==data['period'].school_year.grading_scheme
        assignment=teaching_choices(request.user).filter(section=data['section'],subject=data['subject']).first() if user_role(request.user)=='teacher' and current_period else None
    selected_section = filters.cleaned_data.get('section') if filters.is_bound and not filters.errors else None
    kinder = book.profile == 'KINDER' if book else bool(selected_section and selected_section.grade_level.department == 'KINDER')
    if not book and not selected_section and user_role(request.user) == 'teacher':
        choices = teaching_choices(request.user)
        kinder = choices.exists() and not choices.exclude(section__grade_level__department='KINDER').exists()
    if kinder:
        filters.fields['subject'].label = 'Learning record'
    assessments,rows=grade_rows(book) if book else ([],[])
    order={'WW':0,'PT':1,'QA':2,'KD':0}
    assessments.sort(key=lambda a:(order[a.category],a.pk))
    for row in rows:row['cells'].sort(key=lambda c:(order[c['assessment'].category],c['assessment'].pk))
    from .grade_presentation import prepare_rows, navigation_params
    groups=prepare_rows(book,assessments,rows) if book else []
    for group in groups:
        for i,assessment in enumerate(group['tasks'],1):assessment.column_name=f"{group['code']}{i}"
    total_students=len(rows)
    finalization_complete=bool(rows) and all(row['remarks']=='Descriptive assessment' if book.profile=='KINDER' else row['ready'] and row['quarterly_grade'] is not None for row in rows) if book else False
    search=request.GET.get('q','').strip()[:150]
    if search:
        tokens=search.casefold().replace(',',' ').split()
        rows=[row for row in rows if all(token in ' '.join([row['student'].first_name,row['student'].middle_name,row['student'].last_name,row['student'].lrn]).casefold() for token in tokens)]
    component=request.GET.get('component','')
    if component not in {group['code'] for group in groups}:component=groups[0]['code'] if groups else 'WW'
    history=LogEntry.objects.filter(content_type=ContentType.objects.get_for_model(Gradebook),object_id=str(book.pk)).select_related('user')[:50] if book else []
    page=Paginator(rows,30).get_page(request.GET.get('page'))
    requested_student=request.GET.get('student','')
    selected_row=next((row for row in page if str(row['student'].pk)==requested_student),None)
    if selected_row is None:selected_row=next(iter(page),None)
    selected_student=selected_row['student'].pk if selected_row else None
    metadata={'sections':list(filters.fields['section'].queryset.values('id','school_year_id','grade_level_id')),'periods':list(filters.fields['period'].queryset.values('id','school_year_id')),
        'selection':dict(school_year=book.section.school_year_id,grade=book.section.grade_level_id,section=book.section_id,subject=book.subject_id,period=book.period_id) if book else {},'page':page.number,
        'weights':{code:str(value) for (code,_),value in zip([('WW',''),('PT',''),('QA','')],book_weights(book))} if book else {},
        'transmutation':book.policy.transmutation if book and book.policy_id else [],'passing':book.policy.passing_grade if book and book.policy_id else 75,
        'component':component,'student':selected_student,'search':search,'kindergarten':kinder}
    from .kindergarten import RATINGS, ALIASES
    metadata['kindergarten_ratings'] = list(ALIASES) + [value for value, _ in RATINGS] + ['BG','DV','CO','B','D','C']
    tabs=[]
    for key,label,legacy in [('recording','Score Entry','Grade Recording'),('assessments','Assessments','Assessment management'),('computation','Computation','Grade Computation'),('reports','Reports','Grade Reports')]:
        if kinder:
            label = {'recording': 'Observations', 'assessments': 'Competencies', 'computation': 'Assessment Summary', 'reports': 'Progress Reports'}[key]
            legacy = label
        values={name:(request.GET.get(name,'') if filters.is_bound else initial.get(name,'')) for name in filter_keys}
        values['tab']=key
        values.update(component=component,q=search)
        if selected_student is not None:values['student']=selected_student
        if book and page.number>1:values['page']=page.number
        tabs.append({'key':key,'label':label,'legacy':legacy,'active':key==tab,'url':'?'+urlencode(values)})
    report_periods,report_rows=period_report(request.user,book) if book and tab=='reports' else ([],[])
    page_students={row['student'].pk for row in page}
    report_rows=[row for row in report_rows if row['student'].pk in page_students]
    return _page(request,'grade_workspace','grades','Grade Management','Record Kindergarten competency ratings and observations.' if kinder else 'Record and compute student grades.',metadata=metadata,tabs=tabs,
        kindergarten=kinder,kinder_ratings=RATINGS,kinder_rating_values=[value for value, _ in RATINGS],
        report_periods=report_periods,report_rows=report_rows,can_reopen=bool(book and book.is_finalized and can_encode(request.user,book,ignore_finalized=True)),
        book=book,filters=styled(filters),assignment=assignment,tab=tab,groups=groups,assessments=assessments,
        active_component=component,selected_row=selected_row,student_search=search,total_students=total_students,
        finalization_complete=finalization_complete,
        previous_url=navigation_params(initial,tab,component,selected_student,page=page.previous_page_number(),search=search) if page.has_previous() else '',
        next_url=navigation_params(initial,tab,component,selected_student,page=page.next_page_number(),search=search) if page.has_next() else '',
        rows=page,can_encode=bool(book and can_encode(request.user,book)),saved=request.GET.get('saved')=='1',
        books=visible_gradebooks(request.user).order_by('-pk')[:50],principal=user_role(request.user)=='admin',history=history,
        archived_assessments=book.assessments.filter(is_active=False) if book else [],
        archived_students=book.enrollments.filter(is_active=False).select_related('student') if book else [],
        examination_label=dict(assessment_categories(book))['QA'],
        submission_statuses=GradeScore.SubmissionStatus.choices, submission_today=timezone.localdate(),
        period_grade_label='Term Grade' if book and book.period.grading_scheme=='TERM' else 'Quarterly Grade',
        period_report_label='Term Report' if book and book.period.grading_scheme=='TERM' else 'Quarter Report',
        weights=list(zip([label for _,label in assessment_categories(book)],book_weights(book))) if book else [])


@authorized_page('grades')
@require_http_methods(['POST'])
def save_record(request,pk):
    with transaction.atomic():
        get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if not can_encode(request.user,book):return HttpResponseForbidden('Only the assigned Teacher can save scores.')
        try:
            data=json.loads(request.body)
            if not isinstance(data,dict) or type(data.get('version')) is not int or data['version']!=book.version:
                return JsonResponse({'error':'The record changed. Reload before saving.'},status=409)
            reason=data.get('reason','')
            if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:raise ValueError('Enter a recording / correction note (maximum 1000 characters).')
            changes=data.get('changes')
            if not isinstance(changes,list):raise ValueError('Invalid changes.')
            seen=set();pending=[]
            for item in changes:
                if not isinstance(item,dict) or type(item.get('id')) is not int or item['id'] in seen:raise ValueError('Invalid or duplicate score identifier.')
                seen.add(item['id'])
            available={score.pk:score for score in GradeScore.objects.select_related('assessment','enrollment').filter(pk__in=seen,assessment__gradebook=book,enrollment__gradebook=book,assessment__is_active=True,enrollment__is_active=True)}
            for item in changes:
                score=available.get(item['id'])
                if score is None:raise ValueError('A score is no longer available in this record.')
                if score.assessment.assessment_date>timezone.localdate():raise ValueError('Cannot record scores for a future assessment.')
                tracking = parse_submission(item, score) if book.profile != 'KINDER' else None
                old_tracking = submission_values(score)
                if book.profile=='KINDER':
                    if any(name in item for name in SUBMISSION_FIELDS):raise ValueError('Kindergarten uses descriptive observations, not assessment submission statuses.')
                    if not {'rating','observation'}.issubset(item):raise ValueError('Incomplete descriptive score data. Reload before saving.')
                    from .kindergarten import clean_rating
                    rating=clean_rating(item.get('rating',''), score.descriptive_rating)
                    observation=forms.CharField(required=False,max_length=2000).clean(item.get('observation',''))
                    if item.get('value') not in (None,''):raise ValueError('Kindergarten uses descriptive assessments.')
                    previous=[score.descriptive_rating,score.observation];new=[rating,observation]
                else:
                    if 'value' not in item and tracking is None:raise ValueError('Missing score value. Reload before saving; use an explicit blank to clear a score.')
                    value=forms.DecimalField(required=False,min_value=0,max_value=score.assessment.max_score,max_digits=8,decimal_places=2).clean(item['value']) if 'value' in item else score.raw_score
                    previous=score.raw_score;new=value
                if previous!=new or (tracking is not None and tracking != old_tracking):pending.append((score,previous,new,old_tracking,tracking))
        except (ValueError,TypeError,forms.ValidationError) as exc:
            message=' '.join(exc.messages) if isinstance(exc,forms.ValidationError) else str(exc)
            return JsonResponse({'error':message},status=400)
        # Validation errors are handled above. Write failures must escape this
        # transaction so that scores, audit entries, version and results roll back.
        recorded_at=timezone.now()
        for score,previous,new,old_tracking,tracking in pending:
            if book.profile=='KINDER':score.descriptive_rating,score.observation=new
            else:score.raw_score=new
            if previous != new:score.recorded_at=recorded_at;score.recorded_by=request.user
            apply_submission(score, tracking, request.user, recorded_at)
        if pending:
            fields=['descriptive_rating','observation'] if book.profile=='KINDER' else ['raw_score']
            GradeScore.objects.bulk_update([entry[0] for entry in pending],fields+['recorded_at','recorded_by',*SUBMISSION_WRITE_FIELDS])
            _log(request,book,message=json.dumps({'action':'scores updated','changes':[{'score_id':s.pk,'previous':previous,'current':new,'previous_submission':old_tracking,'submission':submission_values(s)} for s,previous,new,old_tracking,tracking in pending],'reason':reason.strip()},default=str))
            book.version+=1;book.save(update_fields=['version']);save_results(book,actor=request.user)
        return JsonResponse({'version':book.version,'saved':len(pending)})


@authorized_page('grades')
@require_http_methods(['GET','POST'])
def archive_entry(request,pk,kind,entry_pk,restore=False):
    if kind not in ('assessment','student'):
        from django.http import Http404
        raise Http404
    with transaction.atomic():
        if request.method=='POST':get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if not can_encode(request.user,book):return HttpResponseForbidden('Only the assigned Teacher can change this record.')
        entry=get_object_or_404(book.assessments if kind=='assessment' else book.enrollments,pk=entry_pk)
        form=RemovalForm(request.POST if request.method=='POST' else None,initial={'version':book.version})
        has_scores=entry.scores.exclude(raw_score=None).exists() or entry.scores.exclude(descriptive_rating='',observation='').exists()
        has_tracking=entry.scores.exclude(submission_status='UNKNOWN').exists()
        warning='This entry contains recorded scores. ' if has_scores else 'This entry contains saved submission tracking. ' if has_tracking else ''
        form.fields['confirm'].label=warning+'I confirm this change. Previous scores and submission records remain stored for audit and restoration.'
        if request.method=='POST' and form.is_valid() and not changed(form,book,request.user):
            entry.is_active=restore;entry.save(update_fields=['is_active'])
            if restore:
                if kind=='assessment':
                    for e in book.enrollments.filter(is_active=True):GradeScore.objects.get_or_create(assessment=entry,enrollment=e)
                else:
                    for a in book.assessments.filter(is_active=True):GradeScore.objects.get_or_create(assessment=a,enrollment=entry)
            book.version+=1;book.save(update_fields=['version']);save_results(book,actor=request.user)
            _log(request,book,message=f'{"Restored" if restore else "Archived"} {kind} {entry.pk}; scores retained. Reason: {form.cleaned_data["reason"]}')
            return redirect('academic:gradebook_detail',pk=pk)
    label=entry.title if kind=='assessment' else str(entry.student)
    return form_page(request,form,f'{"Restore" if restore else "Remove"} {kind}: {label}',book)


@authorized_page('grades')
@require_http_methods(['GET','POST'])
def settings_page(request):
    if user_role(request.user)!='admin':return HttpResponseForbidden('Principal access only.')
    mapping=request.GET.get('mapping')=='1'
    instance=None
    if mapping and request.method=='POST' and request.POST.get('subject','').isdigit():instance=GradeSubjectRule.objects.filter(subject_id=request.POST['subject']).first()
    form=SubjectRuleForm(request.POST if request.method=='POST' else None,instance=instance) if mapping else PolicyForm(request.POST if request.method=='POST' else None,initial={'weights':DEFAULT_POLICY_WEIGHTS,'transmutation':[]})
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            if mapping:
                policy,_=GradeSubjectRule.objects.update_or_create(subject=form.cleaned_data['subject'],defaults={'profile':form.cleaned_data['profile'],'updated_by':request.user})
            else:
                list(GradePolicy.objects.select_for_update())
                policy=form.save(commit=False);policy.created_by=request.user
                if form.cleaned_data['activate']:GradePolicy.objects.filter(is_default=True).update(is_default=False);policy.is_default=True
                policy.save()
            _log(request,policy,created=True,message='Saved grading configuration. Existing gradebooks retain their policy and scores.')
        return redirect('academic:grades')
    return form_page(request,form,'Subject category mapping' if mapping else 'Create Grading Policy Version')


@authorized_page('grades')
@require_http_methods(['GET','POST'])
def adopt_policy(request,pk):
    with transaction.atomic():
        if request.method=='POST':get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if book.profile == 'KINDER':return HttpResponseForbidden('Kindergarten uses descriptive assessment, not numerical grading policies.')
        if not can_encode(request.user,book):return HttpResponseForbidden('Only the assigned Teacher can apply a policy.')
        form=AdoptPolicyForm(request.POST if request.method=='POST' else None,initial={'version':book.version,'policy':book.policy_id})
        if request.method=='POST' and form.is_valid():
            from .grade_services import policy_applies
            if not policy_applies(form.cleaned_data['policy'],book.section):
                form.add_error('policy','This policy does not apply to the selected school year or grade level.')
        if request.method=='POST' and form.is_valid() and book.policy_id and GRADE_4_10_KEY in book.policy.weights and is_grade_4_10(book.section) and form.cleaned_data['policy'].weights.get(GRADE_4_10_KEY)!=[20,50,30]:
            form.add_error('policy','Select a policy with the confirmed Grades 4-10 weights (20/50/30).')
        if request.method=='POST' and form.is_valid() and not changed(form,book,request.user):
            book.policy=form.cleaned_data['policy'];book.version+=1;book.save(update_fields=['policy','version']);save_results(book,actor=request.user)
            _log(request,book,message=f'Applied policy {book.policy_id}. Reason: {form.cleaned_data["reason"]}')
            return redirect('academic:gradebook_detail',pk=pk)
    return form_page(request,form,'Apply Grading Policy',book)


@authorized_page('grades')
@require_safe
def print_record(request,pk):
    book=get_object_or_404(visible_gradebooks(request.user),pk=pk);assessments,rows=grade_rows(book)
    if book.profile == 'KINDER':
        history = request.GET.get('report') == 'history'
        periods, report_rows = period_report(request.user, book) if history else ([], [])
        return render(request, 'eduguard/kindergarten_print.html', {'book': book, 'rows': rows,
            'assessments': assessments, 'history_report': history, 'report_periods': periods,
            'report_rows': report_rows, 'printing': True})
    labels={'period_grade_label':'Term Grade' if book.period.grading_scheme=='TERM' else 'Quarterly Grade',
            'period_report_label':'Term Report' if book.period.grading_scheme=='TERM' else 'Quarter Report'}
    if request.GET.get('report')=='history':
        periods,history=period_report(request.user,book)
        return render(request,'eduguard/grade_report_print.html',{'book':book,'periods':periods,'report_rows':history,**labels})
    return render(request,'eduguard/grade_print.html',{'book':book,'assessments':assessments,'rows':rows,**labels})


def export_record(request,pk):
    book=get_object_or_404(visible_gradebooks(request.user),pk=pk);assessments,rows=grade_rows(book)
    grade_label='Term Grade' if book.period.grading_scheme=='TERM' else 'Quarterly Grade'
    response=HttpResponse(content_type='text/csv; charset=utf-8');response['Content-Disposition']=f'attachment; filename="class-record-{pk}.csv"';response.write('\ufeff')
    writer=csv.writer(response)
    writer.writerow([_csv_cell(v) for v in [book.subject.name,str(book.section),str(book.period)]])
    if book.profile == 'KINDER':
        from .kindergarten import rating_label
        if request.GET.get('report') == 'history':
            periods, history = period_report(request.user, book)
            writer.writerow(['Student ID', 'Student', 'LRN'] + [label for p in periods
                for label in [p.name + ' Competencies / observations', p.name + ' Status']])
            for row in history:
                values = [row['student'].pk, str(row['student']), row['student'].lrn]
                for cell in row['cells']:
                    values.extend(['\n'.join(f"{e['title']}: {e['rating'] or 'Not yet rated'}; {e['observation']}" for e in cell['entries']), cell['status']])
                writer.writerow([_csv_cell(value) for value in values])
        else:
            writer.writerow(['Student ID', 'Student', 'LRN'] + [label for a in assessments
                for label in [a.title + ' Rating', a.title + ' Observation']] + ['Assessment status', 'Record status'])
            for row in rows:
                values = [row['student'].pk, str(row['student']), row['student'].lrn]
                for cell in row['cells']:
                    score = cell['score']
                    values.extend([(rating_label(score.descriptive_rating) or score.descriptive_rating) if score else '', score.observation if score else ''])
                values.extend([row['remarks'], 'Finalized' if book.is_finalized else 'Provisional'])
                writer.writerow([_csv_cell(value) for value in values])
        return response
    if request.GET.get('report')=='history':
        periods,history=period_report(request.user,book)
        writer.writerow(['Student ID','Student','LRN']+[value for p in periods for value in [p.name+' Initial Grade',p.name+' '+grade_label,p.name+' Status']])
        for row in history:
            values=[row['student'].pk,str(row['student']),row['student'].lrn]
            for cell in row['cells']:values.extend([cell['initial'] if cell['initial'] is not None else '',cell['grade'] if cell['grade'] is not None else '',cell['status']])
            writer.writerow([_csv_cell(value) for value in values])
        return response
    writer.writerow(['No.','Student','LRN']+[f'{a.title} ({a.max_score if a.max_score is not None else "descriptive"})' for a in assessments]+['Initial Grade',grade_label,'Remarks','Record status'])
    for i,row in enumerate(rows,1):
        values=[i,str(row['student']),row['student'].lrn]
        for cell in row['cells']:
            s=cell['score'];values.append((f'{s.descriptive_rating}: {s.observation}' if book.profile=='KINDER' else s.raw_score if s.raw_score is not None else '') if s else '')
        values.extend([row['initial_grade'] if row['ready'] else '',row['quarterly_grade'] if row['quarterly_grade'] is not None else '',row['remarks'],'Finalized' if book.is_finalized else 'Provisional'])
        writer.writerow([_csv_cell(v) for v in values])
    return response
