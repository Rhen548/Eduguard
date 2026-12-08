from decimal import Decimal, ROUND_HALF_UP
import re
from django.db.models import Q

from .models import Gradebook, TeachingAssignment, GradeSubjectRule, GradeResult, GradePolicy


WEIGHTS = {"LANGUAGE": (30, 50, 20), "MATH_SCIENCE": (40, 40, 20), "SKILLS": (20, 60, 20)}
GRADE_4_10_KEY = 'GRADE_4_10'
GRADE_4_10_WEIGHTS = [20, 50, 30]
DEFAULT_POLICY_WEIGHTS = {**WEIGHTS, GRADE_4_10_KEY: GRADE_4_10_WEIGHTS}
CATEGORIES = [("WW", "Written Work"), ("PT", "Performance Tasks"), ("QA", "Quarterly Assessment")]


def is_grade_4_10(section):
    return section.grade_level.department != 'KINDER' and 4 <= section.grade_level.level_order <= 10


def scoped_policy(policy, actor=None):
    """Create/reuse an immutable version; never edit an old policy's weights."""
    if policy and policy.weights.get(GRADE_4_10_KEY) == GRADE_4_10_WEIGHTS:
        return policy
    weights = {key: list(values) for key, values in (policy.weights if policy else WEIGHTS).items()}
    weights[GRADE_4_10_KEY] = GRADE_4_10_WEIGHTS
    name = f'Grades 4-10: 20/50/30 (source policy {policy.pk if policy else "none"})'
    version, _ = GradePolicy.objects.get_or_create(name=name, defaults={
        'weights': weights, 'transmutation': policy.transmutation if policy else [],
        'passing_grade': policy.passing_grade if policy else 75, 'created_by': actor,
        'reference': 'Project-confirmed: all subjects in Grades 4-10 use WW 20%, PT 50%, Examination 30%. ' +
                     (policy.reference if policy else 'Transmutation remains pending.')})
    if version.weights != {key: list(value) for key, value in weights.items()} or version.transmutation != (policy.transmutation if policy else []) or version.passing_grade != (policy.passing_grade if policy else 75):
        raise ValueError('Existing scoped policy name has different settings; review configuration.')
    return version


def assessment_categories(book):
    scoped = book and is_grade_4_10(book.section) and book.policy_id and GRADE_4_10_KEY in book.policy.weights
    return [(code, 'Examination' if code == 'QA' and scoped else label) for code, label in CATEGORIES]


def teaching_choices(user):
    return TeachingAssignment.objects.filter(teacher=user, teacher__is_active=True, teacher__role="TEACHER", is_active=True,
        subject__is_active=True).filter(Q(section__school_year__is_active=True) | Q(section__gradebooks__early_warning_demo__isnull=False)).filter(Q(section__grade_level__department="KINDER") | Q(section__grade_level__level_order__gte=1,section__grade_level__level_order__lte=10)).select_related("subject", "section__grade_level", "section__school_year").distinct()


def visible_gradebooks(user):
    from .views import user_role
    books = Gradebook.objects.select_related("teacher", "subject", "section__school_year", "section__grade_level", "period__school_year", "policy")
    return books if user_role(user) == "admin" else books.filter(teacher=user)


def can_encode(user, book, ignore_finalized=False):
    from .views import user_role
    return (ignore_finalized or not book.is_finalized) and user_role(user) == "teacher" and book.teacher_id == user.pk and book.period.school_year_id == book.section.school_year_id and teaching_choices(user).filter(subject_id=book.subject_id, section_id=book.section_id).exists()


def rounded(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def subject_profile(subject, section=None):
    if section is not None and section.grade_level.department == "KINDER":
        return "KINDER"
    rule=GradeSubjectRule.objects.filter(subject=subject).first()
    if rule:return rule.profile
    groups={"MATH_SCIENCE":{"MATH","MATHEMATICS","SCIENCE","AGHAM"},
            "LANGUAGE":{"ENGLISH","ENG","FILIPINO","FIL","LANGUAGE","LANGUAGES","READING","READINGANDLITERACY","MOTHERTONGUE","AP","ARALINGPANLIPUNAN","ESP","EDUKASYONSAPAGPAPAKATAO"},
            "SKILLS":{"MAPEH","EPP","TLE","EDUKASYONGPANTAHANANATPANGKABUHAYAN","TECHNOLOGYANDLIVELIHOODEDUCATION"}}
    tokens={re.sub(r"[^A-Z0-9]","",value.upper()) for value in [subject.code,subject.name]}
    matches=[profile for profile,aliases in groups.items() if tokens & aliases]
    return matches[0] if len(matches)==1 else None


def book_weights(book):
    if book.profile=="KINDER":return ()
    if book.policy_id and book.policy.applicability.get('school_year')=='2026-2027':
        return tuple(Decimal(str(value)) for value in book.policy.weights[book.profile])
    if is_grade_4_10(book.section) and book.policy_id and GRADE_4_10_KEY in book.policy.weights:
        return tuple(Decimal(str(v)) for v in book.policy.weights[GRADE_4_10_KEY])
    return tuple(Decimal(str(v)) for v in (book.policy.weights.get(book.profile,WEIGHTS[book.profile]) if book.policy_id else WEIGHTS[book.profile]))


def default_policy_for(section):
    from django.core.exceptions import ValidationError
    if section.grade_level.department=='KINDER':return None
    policy=GradePolicy.objects.filter(is_default=True).first()
    if policy and policy.applicability:
        scope=policy.applicability
        if (section.school_year.name!=scope.get('school_year') or
                not scope.get('minimum_grade',1)<=section.grade_level.level_order<=scope.get('maximum_grade',10)):
            raise ValidationError('Configure an approved grading policy for this school year and grade level first.')
    return policy


def policy_applies(policy,section):
    scope=policy.applicability
    return not scope or (section.school_year.name==scope.get('school_year') and
        scope.get('minimum_grade',1)<=section.grade_level.level_order<=scope.get('maximum_grade',10))


def transmute(initial, policy):
    if initial is None or policy is None or not policy.transmutation:return None
    value=rounded(initial)
    eligible=[item for item in policy.transmutation if Decimal(str(item["minimum"])) <= value]
    return int(eligible[-1]["grade"]) if eligible else None


def grade_rows(book):
    assessments = list(book.assessments.filter(is_active=True).order_by("pk").prefetch_related("scores"))
    assessments.sort(key=lambda a:({'WW':0,'PT':1,'QA':2,'KD':0}[a.category],a.pk))
    scores = {(s.enrollment_id, s.assessment_id): s for a in assessments for s in a.scores.all()}
    rows = []
    weights = book_weights(book)
    for enrollment in book.enrollments.filter(is_active=True).select_related("student"):
        components = []
        exact_total = Decimal(0)
        ready = True
        for (code, label), weight in zip(assessment_categories(book), weights):
            tasks = [a for a in assessments if a.category == code]
            values = [scores.get((enrollment.pk, a.pk)) for a in tasks]
            complete = bool(tasks) and all(s is not None and s.raw_score is not None for s in values)
            maximum = sum((a.max_score for a in tasks), Decimal(0))
            earned = sum((s.raw_score for s in values if s is not None and s.raw_score is not None), Decimal(0))
            percentage = earned / maximum * 100 if complete else None
            weighted = percentage * Decimal(str(weight)) / 100 if complete else None
            if weighted is not None:
                exact_total += weighted
            else:
                ready = False
            components.append({"code": code, "label": label, "weight": weight, "earned": earned, "maximum": maximum,
                "complete": complete, "percentage": rounded(percentage) if complete else None,
                "weighted": rounded(weighted) if complete else None})
        cells=[{"assessment":a,"score":scores.get((enrollment.pk,a.pk))} for a in assessments]
        if book.profile=="KINDER":ready=False
        initial=rounded(exact_total) if ready else None
        quarter=transmute(initial,book.policy if book.policy_id else None)
        remarks="Descriptive assessment" if book.profile=="KINDER" else "Incomplete" if not ready else "Policy pending" if quarter is None else "Passed" if quarter>=book.policy.passing_grade else "Did not meet passing grade"
        if book.profile=='KINDER':
            from .kindergarten import has_rating
            if not cells or any(not has_rating(c['score']) for c in cells):
                remarks='Incomplete observations'
        rows.append({"enrollment": enrollment, "student": enrollment.student, "components": components,"cells":cells,
                     "ready": ready, "initial_grade":initial,"quarterly_grade":quarter,"remarks":remarks})
    return assessments, rows


def save_results(book,actor=None):
    assessments,rows=grade_rows(book)
    for row in rows:
        components=[{k:str(v) if isinstance(v,Decimal) else v for k,v in c.items()} for c in row["components"]]
        GradeResult.objects.update_or_create(enrollment=row["enrollment"],defaults={"book_version":book.version,
            "initial_grade":row["initial_grade"],"quarterly_grade":row["quarterly_grade"],"remarks":row["remarks"],"components":components})
    from .early_warning.sources import capture_state
    capture_state(book,actor=actor,assessments=assessments,rows=rows)
    from .early_warning.academic_observations import capture_observation
    capture_observation(book,actor=actor,rows=rows)


def academic_history(user,student_id,finalized_only=False):
    """Read-only, scoped academic source for future Early Warning integration; no inference."""
    from .views import user_role
    if user_role(user) not in {"admin","teacher"}:return []
    results=GradeResult.objects.filter(enrollment__student_id=student_id,enrollment__is_active=True,
        enrollment__gradebook__in=visible_gradebooks(user)).select_related("enrollment__gradebook__subject","enrollment__gradebook__period","enrollment__gradebook__section__school_year").order_by("enrollment__gradebook__section__school_year__name","enrollment__gradebook__subject_id","enrollment__gradebook__period__order")
    output=[];previous={}
    for result in results:
        book=result.enrollment.gradebook
        if finalized_only and not book.is_finalized:continue
        if result.book_version!=book.version:continue
        key=(book.section.school_year_id,book.subject_id,book.period.grading_scheme)
        prior_entry=previous.get(key)
        prior=prior_entry[1] if prior_entry and prior_entry[0]==book.period.order-1 else None
        delta=result.quarterly_grade-prior if result.quarterly_grade is not None and prior is not None else None
        output.append({"subject_id":book.subject_id,"subject":book.subject.name,"school_year":book.section.school_year.name,
            "period":book.period.name,"initial_grade":result.initial_grade,"quarterly_grade":result.quarterly_grade,
            "student_id":student_id,"section_id":book.section_id,"period_order":book.period.order,
            "previous_quarterly_grade":prior,"change_from_previous":delta,"book_version":book.version,"provisional":not book.is_finalized,"finalized":book.is_finalized})
        previous[key]=(book.period.order,result.quarterly_grade)
    return output
