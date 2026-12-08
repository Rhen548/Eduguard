import json
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe

from .grade_forms import BookForm, AssessmentForm, ScoresForm, AddStudentForm, WeightForm
from .grade_services import can_encode, teaching_choices, visible_gradebooks, save_results, subject_profile, scoped_policy, is_grade_4_10, assessment_categories, book_weights
from .models import Gradebook, GradeEnrollment, GradeAssessment, GradeScore, Student, GradingPeriod,GradePolicy
from .school_admin_views import _log
from .views import _page, authorized_page, user_role
from .submission_tracking import submission_values, apply_submission, SUBMISSION_WRITE_FIELDS


def styled(form):
    for field in form.fields.values():
        if not field.widget.is_hidden:
            field.widget.attrs["class"] = "select-input" if field.widget.__class__.__name__ == "Select" else "text-input"
    return form


def form_page(request, form, title, book=None):
    kinder = bool(book and book.profile == 'KINDER')
    if not book and 'assignment' in form.fields:
        assignments = form.fields['assignment'].queryset
        kinder = assignments.exists() and not assignments.exclude(section__grade_level__department='KINDER').exists()
        if kinder:
            form.fields['assignment'].label = 'Your Kindergarten class / learning record'
    if kinder:
        title = {'Create Gradebook': 'Create Kindergarten Assessment Record', 'Add Assessment': 'Add Competency', 'Edit Assessment': 'Edit Competency'}.get(title, title)
    return _page(request, "grade_form", "grades", title, "Manage class records and confirmed grading settings.", form=styled(form), book=book,
        kindergarten=kinder,
        period_grade_label='Term Grade' if book and book.period.grading_scheme=='TERM' else 'Quarterly Grade',
        policy_form='weights' in form.fields,mapping_form='subject' in form.fields and 'profile' in form.fields,
        weights=list(zip([label for _, label in assessment_categories(book)], book_weights(book))) if book else [])


def changed(form, book, user):
    if form.cleaned_data["version"] != book.version:
        form.add_error(None, "This gradebook changed. Reload and review the latest data before saving.")
        return True
    if not can_encode(user, book):
        form.add_error(None, "Your teaching access changed. Reload and check your assignment.")
        return True
    return False


@authorized_page("grades")
@require_safe
def grade_list(request):
    from .grade_workspace import workspace
    return workspace(request)


@authorized_page("grades")
@require_http_methods(["GET", "POST"])
def gradebook_create(request):
    if user_role(request.user) != "teacher":
        return HttpResponseForbidden("Subject Teachers create gradebooks. Principal access is read-only.")
    form = BookForm(request.POST if request.method=="POST" else None, user=request.user)
    if request.method=="POST" and form.is_valid():
        try:
            with transaction.atomic():
                assignment = get_object_or_404(teaching_choices(request.user).select_for_update(), pk=form.cleaned_data["assignment"].pk)
                period = get_object_or_404(GradingPeriod.objects.select_for_update().select_related("school_year"),pk=form.cleaned_data["period"].pk)
                students = list(Student.objects.select_for_update().filter(section=assignment.section, status="ACTIVE").order_by("pk"))
                if period.school_year_id != assignment.section.school_year_id or not period.school_year.is_active or period.grading_scheme != period.school_year.grading_scheme:
                    form.add_error("period", "The grading period no longer matches an active class school year.")
                else:
                    from .grade_services import default_policy_for
                    policy = default_policy_for(assignment.section)
                    if is_grade_4_10(assignment.section):
                        policy = scoped_policy(policy)
                    book = Gradebook.objects.create(teacher=request.user, subject=assignment.subject, section=assignment.section,
                                                   period=period, profile=form.cleaned_data["profile"],policy=policy)
                    GradeEnrollment.objects.bulk_create([GradeEnrollment(gradebook=book, student=s) for s in students])
                    save_results(book,actor=request.user)
                    _log(request, book, created=True, message="Created gradebook with confirmed weights and a fixed student roster.")
        except IntegrityError:
            form.add_error(None, "A gradebook already exists for this subject, class and period. Check existing gradebooks or contact the Principal.")
        except ValidationError as error:
            form.add_error(None,error)
        else:
            if not form.errors:
                return redirect("academic:gradebook_detail", pk=book.pk)
    return form_page(request, form, "Create Gradebook")


@authorized_page("grades")
@require_safe
def gradebook_detail(request, pk):
    from .grade_workspace import workspace
    return workspace(request,book_pk=pk)


@authorized_page("grades")
@require_http_methods(["GET","POST"])
def assessment_form(request, pk, assessment_pk=None):
    with transaction.atomic():
        if request.method=="POST":
            get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if not can_encode(request.user,book): return HttpResponseForbidden("Only the assigned gradebook Teacher may encode assessments.")
        assessment=get_object_or_404(book.assessments,is_active=True,pk=assessment_pk) if assessment_pk else None
        original_values=tuple(getattr(assessment,name) for name in ["title","category","max_score","assessment_date","due_date"]) if assessment else None
        before={name:str(getattr(assessment,name)) for name in ["title","category","max_score","assessment_date","due_date"]} if assessment else None
        form=AssessmentForm(request.POST if request.method=="POST" else None,instance=assessment,book=book,initial={} if assessment else {"category":request.GET.get("category","WW")})
        if request.method=="POST" and form.is_valid() and not changed(form,book,request.user):
            assessment=form.save(commit=False);assessment.gradebook=book
            if original_values is not None and original_values==tuple(getattr(assessment,name) for name in ["title","category","max_score","assessment_date","due_date"]):
                messages.info(request,"No assessment changes to save.")
                return redirect("academic:gradebook_detail",pk=pk)
            assessment.save()
            if before is None:
                GradeScore.objects.bulk_create([GradeScore(assessment=assessment,enrollment=e) for e in book.enrollments.filter(is_active=True)])
            book.version+=1;book.save(update_fields=["version"])
            save_results(book,actor=request.user)
            _log(request,book,message=json.dumps({"action":"assessment edited" if before else "assessment created","assessment":assessment.pk,
                 "previous":before,"current":{name:str(getattr(assessment,name)) for name in ["title","category","max_score","assessment_date","due_date"]},"reason":form.cleaned_data.get("reason","")}))
            return redirect("academic:gradebook_detail",pk=pk)
    return form_page(request,form,"Edit Assessment" if assessment_pk else "Add Assessment",book)


@authorized_page("grades")
@require_http_methods(["GET","POST"])
def score_entry(request,pk,assessment_pk):
    with transaction.atomic():
        if request.method=="POST":get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        readonly=not can_encode(request.user,book)
        if request.method=="POST" and readonly:return HttpResponseForbidden("Only the assigned gradebook Teacher may encode scores.")
        assessment=get_object_or_404(book.assessments,is_active=True,pk=assessment_pk)
        if book.profile=="KINDER":return redirect("academic:gradebook_detail",pk=pk)
        page=Paginator(assessment.scores.filter(enrollment__is_active=True).select_related("enrollment__student","assessment__gradebook"),30).get_page(request.GET.get("page"))
        scores=list(page.object_list)
        form=ScoresForm(request.POST if request.method=="POST" else None,assessment=assessment,scores=scores)
        if request.method=="POST" and form.is_valid() and not changed(form,book,request.user):
            expected=[f"{prefix}_{s.pk}" for s in scores for prefix in ["score","submitted"]]
            if any(name not in request.POST for name in expected):
                form.add_error(None,"The score sheet is incomplete. Reload before submitting again.")
            elif assessment.assessment_date > timezone.localdate():
                form.add_error(None,"Scores cannot be recorded for a future assessment date.")
            else:
                changes=[]
                for s in scores:
                    value=form.cleaned_data[f"score_{s.pk}"]
                    tracking=form.cleaned_data[f'submission_{s.pk}']
                    previous_submission=submission_values(s)
                    if value!=s.raw_score or tracking!=previous_submission:
                        changes.append({"student_id":s.enrollment.student_id,"old_score":str(s.raw_score),"new_score":str(value),"previous_submission":previous_submission,"submission":tracking})
                        stamp=timezone.now()
                        if value!=s.raw_score:s.raw_score=value;s.recorded_at=stamp;s.recorded_by=request.user
                        apply_submission(s,tracking,request.user,stamp)
                        s.save(update_fields=["raw_score","recorded_at","recorded_by",*SUBMISSION_WRITE_FIELDS])
                if changes:
                    book.version+=1;book.save(update_fields=["version"])
                    save_results(book,actor=request.user)
                    _log(request,book,message=json.dumps({"action":"scores updated","assessment":assessment.pk,"changes":changes,"reason":form.cleaned_data["reason"]},default=str))
                messages.success(request,"Scores saved. Blank scores remain unrecorded; zero is a recorded score.")
                return redirect("academic:gradebook_detail",pk=pk)
    styled(form)
    return _page(request,"grade_scores","grades","Review Assessment Scores" if readonly else "Encode Assessment Scores",str(book),book=book,assessment=assessment,form=form,readonly=readonly,
                 assessment_label=dict(assessment_categories(book)).get(assessment.category,assessment.get_category_display()),
                 score_page=page,score_rows=[{"student":s.enrollment.student,"raw_display":s.raw_score if s.raw_score is not None else "Unrecorded","submitted_on":s.submitted_on,"submission_as_of":s.submission_as_of,"submission_label":s.get_submission_status_display(),"status":form[f"status_{s.pk}"],"asof":form[f"asof_{s.pk}"],"score":form[f"score_{s.pk}"],"submitted":form[f"submitted_{s.pk}"]} for s in scores])


@authorized_page("grades")
@require_http_methods(["GET","POST"])
def add_student(request,pk):
    with transaction.atomic():
        if request.method=="POST":get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if not can_encode(request.user,book):return HttpResponseForbidden("Only the gradebook Teacher can add roster members.")
        form=AddStudentForm(request.POST if request.method=="POST" else None,book=book)
        if request.method=="POST" and form.is_valid() and not changed(form,book,request.user):
            student=get_object_or_404(Student.objects.select_for_update(),pk=form.cleaned_data["student"].pk,section=book.section,status="ACTIVE")
            enrollment,created=GradeEnrollment.objects.get_or_create(gradebook=book,student=student)
            restored=not enrollment.is_active
            if restored:enrollment.is_active=True;enrollment.save(update_fields=["is_active"])
            for a in book.assessments.all():GradeScore.objects.get_or_create(assessment=a,enrollment=enrollment)
            book.version+=1;book.save(update_fields=["version"])
            save_results(book,actor=request.user)
            _log(request,book,message=f"Restored student {student.pk} to gradebook roster; previous scores retained." if restored else f"Added student {student.pk} to gradebook roster; existing assessments start unrecorded for this student.")
            return redirect("academic:gradebook_detail",pk=pk)
    return form_page(request,form,"Add Student to Gradebook",book)


@authorized_page("grades")
@require_http_methods(["GET","POST"])
def weight_edit(request,pk):
    with transaction.atomic():
        if request.method=="POST":get_object_or_404(Gradebook.objects.select_for_update(),pk=pk)
        book=get_object_or_404(visible_gradebooks(request.user),pk=pk)
        if not can_encode(request.user,book):return HttpResponseForbidden("Only the gradebook Teacher may change its confirmed weight group.")
        form=WeightForm(request.POST if request.method=="POST" else None,book=book,initial={"profile":book.profile,"version":book.version})
        if request.method=="POST" and form.is_valid() and not changed(form,book,request.user):
            if form.cleaned_data["profile"]!=subject_profile(book.subject,book.section):
                form.add_error("profile","The weight group must match the configured subject category. Ask the Principal to correct the subject mapping first.")
                return form_page(request,form,"Correct Subject Weight Group",book)
            if book.profile!=form.cleaned_data["profile"]:
                previous=book.profile;book.profile=form.cleaned_data["profile"];book.version+=1;book.save(update_fields=["profile","version"])
                _log(request,book,message=f"Changed weight group from {previous} to {book.profile}. Initial Grades recompute from retained raw scores. Reason: {form.cleaned_data['reason']}")
                save_results(book,actor=request.user)
            return redirect("academic:gradebook_detail",pk=pk)
    return form_page(request,form,"Correct Subject Weight Group",book)


@authorized_page("grades")
@require_safe
def grade_export(request,pk):
    from .grade_workspace import export_record
    return export_record(request,pk)
