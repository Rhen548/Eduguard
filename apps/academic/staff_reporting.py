"""Read-only staff reports backed by the same scoped records as each workspace."""
import csv
from django.core.paginator import Paginator
from django.db.models import Count,F,Q
from django.http import HttpResponse,HttpResponseForbidden
from django.urls import reverse
from django.views.decorators.http import require_safe
from .views import authorized_page,_page,user_role
from .grade_services import visible_gradebooks
from .intervention_services import visible_cases
from .models import GradeResult
from .requirement_views import _csv_cell


def csv_response(filename,headers,rows):
    response=HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition']='attachment; filename="'+filename+'"'
    response.write('\ufeff');writer=csv.writer(response)
    writer.writerow(headers)
    for row in rows:writer.writerow([_csv_cell('' if value is None else value) for value in row])
    return response


def report_data(user):
    if user_role(user)=='teacher':
        books=visible_gradebooks(user).annotate(roster_count=Count('enrollments',filter=Q(enrollments__is_active=True))).order_by('-pk')
        complete=GradeResult.objects.filter(enrollment__gradebook__in=books,enrollment__is_active=True,
            book_version=F('enrollment__gradebook__version')).filter(
                Q(initial_grade__isnull=False)|Q(enrollment__gradebook__profile='KINDER',remarks='Descriptive assessment'))
        completed={item['enrollment__gradebook_id']:item['count'] for item in complete.values('enrollment__gradebook_id').annotate(count=Count('pk'))}
        headers=['Record ID','Subject','Class / school year','Grading period','Roster entries','Incomplete assessment records','Record status']
        rows=[]
        for book in books:
            values=[book.pk,str(book.subject),str(book.section),str(book.period),book.roster_count,
                max(0,book.roster_count-completed.get(book.pk,0)),'Finalized' if book.is_finalized else 'Provisional']
            rows.append({'values':values,'url':reverse('academic:gradebook_detail',args=[book.pk])+'?tab=reports','action':'View grade report'})
        metrics=[('Class records',len(rows)),('Finalized records',sum(row['values'][-1]=='Finalized' for row in rows)),
                 ('Incomplete assessment records',sum(row['values'][-2] for row in rows))]
    else:
        cases=visible_cases(user).order_by('-updated_at','-pk')
        headers=['Case ID','Student ID','Student','Subject','Class / school year','Status','Follow-up date']
        rows=[{'values':[case.pk,case.prediction.snapshot.enrollment.student_id,
            str(case.prediction.snapshot.enrollment.student),str(case.prediction.snapshot.source_state.gradebook.subject),
            str(case.prediction.snapshot.source_state.gradebook.section),case.get_status_display(),case.follow_up_on],
            'url':reverse('academic:intervention_detail',args=[case.pk]),'action':'View case'} for case in cases]
        metrics=[('Assigned cases',len(rows)),('Support in progress',sum(row['values'][-2]=='In progress' for row in rows)),
                 ('Resolved cases',sum(row['values'][-2]=='Resolved' for row in rows))]
    return headers,rows,metrics


@authorized_page('reports')
@require_safe
def staff_reports(request):
    if user_role(request.user) not in {'teacher','guidance'}:return HttpResponseForbidden()
    headers,rows,metrics=report_data(request.user)
    if request.GET.get('export')=='csv':
        return csv_response('eduguard-'+user_role(request.user)+'-reports.csv',headers,(row['values'] for row in rows))
    return _page(request,'staff_reports','reports','Reports & Analytics',
        'Saved class records.' if user_role(request.user)=='teacher' else 'Your assigned academic support records.',
        report_headers=headers,report_page=Paginator(rows,30).get_page(request.GET.get('page')),report_metrics=metrics)
