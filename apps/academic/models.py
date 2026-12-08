from django.conf import settings
from django.core.validators import RegexValidator
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from pathlib import Path
from uuid import uuid4


def learning_material_path(instance, filename):
    return f"learning_materials/{uuid4().hex}{Path(filename).suffix.lower()}"


def lesson_plan_path(instance, filename):
    return f"lesson_plans/{uuid4().hex}{Path(filename).suffix.lower()}"


class SchoolYear(models.Model):
    class GradingScheme(models.TextChoices):
        QUARTER = 'QUARTER', 'Four quarters'
        TERM = 'TERM', 'Three terms'

    name = models.CharField(max_length=20, unique=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    grading_scheme = models.CharField(max_length=10, choices=GradingScheme.choices, default=GradingScheme.QUARTER)

    class Meta:
        ordering = ["-name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date must be on or after the start date."})
        if self.is_active and SchoolYear.objects.filter(is_active=True).exclude(pk=self.pk).exists():
            raise ValidationError("Another school year is active. Use Activate in School Setup to switch years.")


class GradeLevel(models.Model):
    class Department(models.TextChoices):
        KINDERGARTEN = "KINDER", "Kindergarten"
        ELEMENTARY = "ELEMENTARY", "Elementary"
        JUNIOR_HIGH = "JHS", "Junior High School"

    name = models.CharField(max_length=30, unique=True)
    level_order = models.PositiveSmallIntegerField(unique=True)
    department = models.CharField(max_length=20, choices=Department.choices)

    class Meta:
        ordering = ["level_order"]

    def __str__(self):
        return self.name


class ClassSection(models.Model):
    name = models.CharField(max_length=100)
    grade_level = models.ForeignKey(
        GradeLevel,
        on_delete=models.PROTECT,
        related_name="sections",
    )
    school_year = models.ForeignKey(
        SchoolYear,
        on_delete=models.PROTECT,
        related_name="sections",
    )
    adviser = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="advisory_sections",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["name", "grade_level", "school_year"],
                name="unique_section_grade_school_year",
            )
        ]

    def __str__(self):
        return f"{self.grade_level} - {self.name} ({self.school_year})"


class Student(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"
        TRANSFERRED = "TRANSFERRED", "Transferred"
        GRADUATED = "GRADUATED", "Graduated"

    lrn = models.CharField(
        max_length=12,
        unique=True,
        validators=[
            RegexValidator(
                regex=r"^\d{12}$",
                message="LRN must contain exactly 12 digits.",
            )
        ],
    )
    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100)
    birth_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    section = models.ForeignKey(
        ClassSection,
        on_delete=models.PROTECT,
        related_name="students",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return f"{self.last_name}, {self.first_name} ({self.lrn})"


class StudentAttendanceQR(models.Model):
    student = models.OneToOneField(Student, on_delete=models.PROTECT, related_name="attendance_qr")
    token = models.UUIDField(default=uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="issued_attendance_qrs")

    def __str__(self):
        return f"Attendance QR for student {self.student_id}"


class AttendanceRecord(models.Model):
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="attendance_records")
    section = models.ForeignKey(ClassSection, on_delete=models.PROTECT, related_name="attendance_records")
    attendance_date = models.DateField()
    time_in = models.DateTimeField()
    time_out = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recorded_attendance")
    time_out_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recorded_time_outs", null=True, blank=True)

    class Meta:
        ordering = ["-attendance_date", "student__last_name", "student__first_name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["student", "attendance_date"], name="unique_student_daily_attendance"),
            models.CheckConstraint(condition=models.Q(time_out__isnull=True) | models.Q(time_out__gte=models.F("time_in")), name="attendance_time_out_after_in"),
        ]

    def __str__(self):
        return f"Student {self.student_id} attendance on {self.attendance_date}"


class LearningMaterial(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=2000)
    file = models.FileField(upload_to=learning_material_path)
    original_filename = models.CharField(max_length=255, editable=False)
    file_size = models.PositiveBigIntegerField(editable=False)
    section = models.ForeignKey(
        ClassSection, on_delete=models.PROTECT, related_name="learning_materials"
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="learning_materials",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-uploaded_at", "-pk"]

    def __str__(self):
        return self.title


class LessonPlan(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        FOR_REVIEW = "FOR_REVIEW", "For Review"
        APPROVED = "APPROVED", "Approved"
        NEEDS_REVISION = "NEEDS_REVISION", "Needs Revision"

    title = models.CharField(max_length=200)
    schedule_assignment = models.OneToOneField(
        "LessonPlanScheduleAssignment", on_delete=models.PROTECT,
        related_name="submission", null=True, blank=True,
    )
    subject = models.CharField(max_length=100)
    coverage = models.CharField(
        max_length=100, blank=True,
        help_text="Optional week or date range covered by the lesson plan.",
    )
    section = models.ForeignKey(
        ClassSection, on_delete=models.PROTECT, related_name="lesson_plans",
    )
    file = models.FileField(upload_to=lesson_plan_path)
    original_filename = models.CharField(max_length=255, editable=False)
    file_size = models.PositiveBigIntegerField(editable=False)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="lesson_plans",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    last_submitted_at = models.DateTimeField(null=True, blank=True, editable=False)
    revision_number = models.PositiveIntegerField(default=1, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    review_comments = models.TextField(max_length=2000, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="reviewed_lesson_plans",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at", "-pk"]

    def __str__(self):
        return self.title


class LessonPlanSchedule(models.Model):
    title = models.CharField(max_length=200)
    section = models.ForeignKey(ClassSection, on_delete=models.PROTECT, related_name="lesson_schedules")
    subject = models.CharField(max_length=100)
    coverage = models.CharField(max_length=100, blank=True)
    deadline = models.DateTimeField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lesson_schedules")
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField(default=1, editable=False)
    is_cancelled = models.BooleanField(default=False, editable=False)
    cancelled_at = models.DateTimeField(null=True, blank=True, editable=False)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                     null=True, blank=True, related_name="cancelled_lesson_schedules")
    cancellation_reason = models.TextField(max_length=2000, blank=True, editable=False)

    class Meta:
        ordering = ["-deadline", "-pk"]

    def __str__(self):
        return f"{self.title} - {self.section}"


class LessonPlanScheduleAssignment(models.Model):
    schedule = models.ForeignKey(LessonPlanSchedule, on_delete=models.PROTECT, related_name="assignments")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lesson_schedule_assignments")
    is_required = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["schedule", "teacher"], name="unique_lesson_schedule_teacher")]
        ordering = ["teacher__last_name", "teacher__first_name", "pk"]

    def timing_status(self, at=None):
        from django.utils import timezone
        if self.schedule.is_cancelled:
            return "Cancelled"
        if not self.is_required:
            return "Removed"
        try:
            submitted_at = self.submission.submitted_at
        except LessonPlan.DoesNotExist:
            return "Missing" if (at or timezone.now()) > self.schedule.deadline else "Pending"
        return "On Time" if submitted_at <= self.schedule.deadline else "Late"

    def __str__(self):
        return str(self.schedule)


class LessonPlanScheduleChange(models.Model):
    schedule = models.ForeignKey(LessonPlanSchedule, on_delete=models.PROTECT, related_name="changes")
    action = models.CharField(max_length=10, choices=[("EDIT", "Edited"), ("CANCEL", "Cancelled")])
    reason = models.TextField(max_length=2000)
    before = models.JSONField()
    after = models.JSONField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lesson_schedule_changes")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-pk"]

    @staticmethod
    def _deadline(snapshot):
        from django.utils.dateparse import parse_datetime
        try:
            return parse_datetime(snapshot.get("deadline", ""))
        except (TypeError, ValueError):
            return None

    @property
    def previous_deadline(self):
        return self._deadline(self.before)

    @property
    def updated_deadline(self):
        return self._deadline(self.after)


class LessonPlanVersion(models.Model):
    lesson_plan = models.ForeignKey(LessonPlan, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    file = models.FileField(upload_to=lesson_plan_path)
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveBigIntegerField()
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lesson_plan_versions",
    )
    submitted_at = models.DateTimeField()

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["lesson_plan", "number"], name="unique_lesson_plan_version")]


class LessonPlanReview(models.Model):
    lesson_plan = models.ForeignKey(LessonPlan, on_delete=models.PROTECT, related_name="reviews")
    revision_number = models.PositiveIntegerField()
    previous_status = models.CharField(max_length=20, choices=LessonPlan.Status.choices)
    status = models.CharField(max_length=20, choices=LessonPlan.Status.choices)
    comments = models.TextField(max_length=2000, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="lesson_plan_reviews",
    )
    reviewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-reviewed_at", "-pk"]


class LearningRequirement(models.Model):
    title = models.CharField(max_length=200)
    subject = models.CharField(max_length=100)
    description = models.TextField(max_length=2000, blank=True)
    due_date = models.DateField()
    section = models.ForeignKey(
        ClassSection, on_delete=models.PROTECT, related_name="learning_requirements",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="learning_requirements",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.title


class RequirementRecord(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUBMITTED = "SUBMITTED", "Submitted"
        MISSING = "MISSING", "Missing"

    requirement = models.ForeignKey(
        LearningRequirement, on_delete=models.PROTECT, related_name="records",
    )
    student = models.ForeignKey(
        Student, on_delete=models.PROTECT, related_name="requirement_records",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    notes = models.TextField(max_length=1000, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="updated_requirement_records",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student__last_name", "student__first_name", "pk"]
        constraints = [models.UniqueConstraint(
            fields=["requirement", "student"], name="unique_requirement_student",
        )]


class RequirementStatusChange(models.Model):
    record = models.ForeignKey(
        RequirementRecord, on_delete=models.PROTECT, related_name="history",
    )
    previous_status = models.CharField(max_length=12, choices=RequirementRecord.Status.choices)
    status = models.CharField(max_length=12, choices=RequirementRecord.Status.choices)
    notes = models.TextField(max_length=1000, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="requirement_status_changes",
    )
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-pk"]


class Subject(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    grade_levels = models.ManyToManyField(GradeLevel, blank=True, related_name='applicable_subjects')

    class Meta:
        ordering = ["code"]

    def clean(self):
        super().clean()
        self.code = self.code.strip().upper()

    def __str__(self):
        return self.name


class TeachingAssignment(models.Model):
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="teaching_assignments",
    )
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="teaching_assignments")
    section = models.ForeignKey(ClassSection, on_delete=models.PROTECT, related_name="teaching_assignments")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["section__school_year__name", "section__name", "subject__code", "teacher__username"]
        constraints = [models.UniqueConstraint(
            fields=["teacher", "subject", "section"], name="unique_teacher_subject_section",
        )]

    def clean(self):
        super().clean()
        if self.is_active and self.teacher_id and (not self.teacher.is_active or self.teacher.role != "TEACHER"):
            raise ValidationError({"teacher": "Select an active Teacher account."})

    def __str__(self):
        return f"{self.teacher} · {self.subject} · {self.section}"


class GradingPeriod(models.Model):
    name = models.CharField(max_length=50)
    school_year = models.ForeignKey(SchoolYear, on_delete=models.PROTECT, related_name="grading_periods")
    order = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    grading_scheme = models.CharField(max_length=10, choices=SchoolYear.GradingScheme.choices, default=SchoolYear.GradingScheme.QUARTER)

    class Meta:
        ordering = ["-school_year__name", "order"]
        constraints = [
            models.UniqueConstraint(fields=["school_year", "name"], name="unique_period_name_per_year"),
            models.UniqueConstraint(fields=["school_year", "grading_scheme", "order"], name="unique_period_scheme_order"),
        ]

    def clean(self):
        super().clean()
        if self.grading_scheme == 'TERM' and self.order is not None and self.order > 3:
            raise ValidationError({'order': 'Three-term calendars use period order 1, 2 or 3.'})
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date must be on or after the start date."})
        if self.school_year_id:
            for field in ("start_date", "end_date"):
                value = getattr(self, field)
                year = self.school_year
                if value and ((year.start_date and value < year.start_date) or (year.end_date and value > year.end_date)):
                    raise ValidationError({field: "Date must fall within the school year's dates."})

    def __str__(self):
        suffix=' — legacy quarter' if self.grading_scheme != self.school_year.grading_scheme else ''
        return f"{self.name} ({self.school_year}){suffix}"


class Gradebook(models.Model):
    class Profile(models.TextChoices):
        LANGUAGE = "LANGUAGE", "Languages / AP / EsP - 30 / 50 / 20"
        MATH_SCIENCE = "MATH_SCIENCE", "Math / Science - 40 / 40 / 20"
        SKILLS = "SKILLS", "MAPEH / EPP / TLE - 20 / 60 / 20"
        KINDER = "KINDER", "Kindergarten - descriptive assessment"

    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="gradebooks")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="gradebooks")
    section = models.ForeignKey(ClassSection, on_delete=models.PROTECT, related_name="gradebooks")
    period = models.ForeignKey(GradingPeriod, on_delete=models.PROTECT, related_name="gradebooks")
    profile = models.CharField(max_length=20, choices=Profile.choices)
    version = models.PositiveIntegerField(default=1)
    policy = models.ForeignKey("GradePolicy", on_delete=models.PROTECT, null=True, blank=True, related_name="gradebooks")
    is_finalized = models.BooleanField(default=False)
    finalized_at = models.DateTimeField(null=True, blank=True)
    finalized_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='finalized_gradebooks')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-section__school_year__name", "section__name", "subject__name", "period__order", "pk"]
        constraints = [models.UniqueConstraint(fields=["subject", "section", "period"], name="unique_subject_section_period_gradebook")]

    def __str__(self):
        return f"{self.subject} - {self.section} - {self.period.name}"


class GradeEnrollment(models.Model):
    gradebook = models.ForeignKey(Gradebook, on_delete=models.PROTECT, related_name="enrollments")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="grade_enrollments")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["student__last_name", "student__first_name", "pk"]
        constraints = [models.UniqueConstraint(fields=["gradebook", "student"], name="unique_gradebook_student")]


class GradeAssessment(models.Model):
    class Category(models.TextChoices):
        WW = "WW", "Written Work"
        PT = "PT", "Performance Task"
        QA = "QA", "Quarterly Assessment"
        KD = "KD", "Kindergarten competency / observation"

    gradebook = models.ForeignKey(Gradebook, on_delete=models.PROTECT, related_name="assessments")
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=2, choices=Category.choices)
    max_score = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    assessment_date = models.DateField()
    due_date = models.DateField()

    class Meta:
        ordering = ["assessment_date", "pk"]
        constraints = [models.CheckConstraint(condition=(models.Q(category="KD", max_score__isnull=True) | (models.Q(max_score__gt=0, max_score__isnull=False) & ~models.Q(category="KD"))), name="grade_assessment_valid_maximum")]

    def __str__(self):
        return self.title


class GradeScore(models.Model):
    class SubmissionStatus(models.TextChoices):
        UNKNOWN = "UNKNOWN", "Unknown / not reviewed"
        SUBMITTED = "SUBMITTED", "Submitted"
        NOT_SUBMITTED = "NOT_SUBMITTED", "Confirmed not submitted"

    assessment = models.ForeignKey(GradeAssessment, on_delete=models.PROTECT, related_name="scores")
    enrollment = models.ForeignKey(GradeEnrollment, on_delete=models.PROTECT, related_name="scores")
    raw_score = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    submitted_on = models.DateField(null=True, blank=True)
    submission_status = models.CharField(max_length=20, choices=SubmissionStatus.choices, default=SubmissionStatus.UNKNOWN)
    submission_as_of = models.DateField(null=True, blank=True)
    submission_recorded_at = models.DateTimeField(null=True, blank=True)
    submission_recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, related_name='reviewed_grade_submissions')
    recorded_at = models.DateTimeField(null=True, blank=True)
    descriptive_rating = models.CharField(max_length=100, blank=True)
    observation = models.TextField(max_length=2000, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="encoded_grade_scores", null=True, blank=True)

    class Meta:
        ordering = ["enrollment__student__last_name", "enrollment__student__first_name", "pk"]
        constraints = [models.UniqueConstraint(fields=["assessment", "enrollment"], name="unique_assessment_enrollment_score"),
                       models.CheckConstraint(condition=models.Q(raw_score__isnull=True) | models.Q(raw_score__gte=0), name="grade_score_nonnegative"),
                       models.CheckConstraint(condition=(
                           models.Q(submission_status='UNKNOWN', submitted_on__isnull=True, submission_as_of__isnull=True)
                           | models.Q(submission_status='SUBMITTED', submitted_on__isnull=False, submission_as_of__isnull=True)
                           | models.Q(submission_status='NOT_SUBMITTED', submitted_on__isnull=True, submission_as_of__isnull=False)
                       ), name='grade_submission_consistent')]


class GradePolicy(models.Model):
    name = models.CharField(max_length=150)
    weights = models.JSONField(default=dict)
    transmutation = models.JSONField(default=list)
    passing_grade = models.PositiveSmallIntegerField(default=75)
    reference = models.TextField(max_length=2000, blank=True)
    applicability = models.JSONField(default=dict,blank=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return self.name


class GradeSubjectRule(models.Model):
    subject = models.OneToOneField(Subject, on_delete=models.PROTECT, related_name="grade_rule")
    profile = models.CharField(max_length=20, choices=[("LANGUAGE", "Languages / AP / EsP"), ("MATH_SCIENCE", "Math / Science"), ("SKILLS", "MAPEH / EPP / TLE")])
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)


class GradeResult(models.Model):
    enrollment = models.OneToOneField(GradeEnrollment, on_delete=models.PROTECT, related_name="computed_result")
    book_version = models.PositiveIntegerField()
    initial_grade = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    quarterly_grade = models.PositiveSmallIntegerField(null=True, blank=True)
    remarks = models.CharField(max_length=100)
    components = models.JSONField(default=list)
    calculated_at = models.DateTimeField(auto_now=True)


class EvidenceQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Early Warning evidence is append-only.')
    def delete(self):
        raise ValidationError('Early Warning evidence cannot be deleted through the application.')
    def bulk_create(self, *args, **kwargs):
        raise ValidationError('Create evidence through the validated preparation service.')
    def bulk_update(self, *args, **kwargs):
        raise ValidationError('Early Warning evidence is append-only.')


class ImmutableEvidence(models.Model):
    content_signature = models.CharField(max_length=128, editable=False)
    objects = EvidenceQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        from django.db import transaction, router
        from .early_warning.integrity import seal
        if not self._state.adding: raise ValidationError('Early Warning evidence is append-only; retain the original record.')
        self.clean()
        alias=kwargs.get('using') or router.db_for_write(type(self),instance=self)
        # The primary key is included in the seal. Both writes commit together.
        with transaction.atomic(using=alias):
            super().save(*args, **kwargs)
            # Seal the persisted representation, including database JSON/float
            # conversion, rather than the pre-write Python representation.
            self.refresh_from_db(using=alias)
            self.content_signature=seal(self)
            super().save(using=alias,update_fields=['content_signature'])

    def delete(self, *args, **kwargs):
        raise ValidationError('Early Warning evidence cannot be deleted through the application.')

    def verify_integrity(self):
        from .early_warning.integrity import verify
        return verify(self)


class EarlyWarningSourceState(ImmutableEvidence):
    gradebook = models.ForeignKey(Gradebook,on_delete=models.PROTECT,related_name='early_warning_sources')
    book_version = models.PositiveIntegerField()
    payload = models.JSONField()
    payload_hash = models.CharField(max_length=64)
    observed_at = models.DateTimeField(default=timezone.now,editable=False)
    observed_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='early_warning_source_states')
    action = models.CharField(max_length=40,default='grade_record_saved')

    class Meta:
        ordering = ['-observed_at','-pk']
        indexes = [models.Index(fields=['gradebook','observed_at'],name='ew_source_book_time')]

    def clean(self):
        from .early_warning.integrity import digest
        if timezone.is_naive(self.observed_at) or abs((timezone.now()-self.observed_at).total_seconds())>60:
            raise ValidationError('Source evidence must be captured now, never backdated.')
        if self.gradebook.created_at>self.observed_at:raise ValidationError('Source evidence cannot precede the class record.')
        if not isinstance(self.payload,dict) or self.payload.get('gradebook_id')!=self.gradebook_id or self.payload.get('book_version')!=self.book_version:
            raise ValidationError('Source evidence does not match its gradebook/version.')
        if digest(self.payload)!=self.payload_hash:raise ValidationError('Source payload hash does not match.')


class EarlyWarningFeatureSnapshot(ImmutableEvidence):
    evaluation_context = models.CharField(max_length=16, choices=[('LIVE','Observed school record'),('DEMO_REPLAY','DEMO historical replay')], default='LIVE')
    enrollment = models.ForeignKey(GradeEnrollment,on_delete=models.PROTECT,related_name='early_warning_snapshots')
    source_state = models.ForeignKey(EarlyWarningSourceState,on_delete=models.PROTECT,related_name='feature_snapshots')
    observation_start = models.DateField()
    cutoff_date = models.DateField()
    mapping_version = models.CharField(max_length=64)
    model_sha256 = models.CharField(max_length=64)
    contract_sha256 = models.CharField(max_length=64)
    features = models.JSONField()
    provenance = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now,editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='early_warning_input_snapshots')

    class Meta:
        ordering = ['-created_at','-pk']
        constraints = [models.UniqueConstraint(fields=['enrollment','cutoff_date','mapping_version','model_sha256'],name='unique_ew_cutoff_model_input')]

    def clean(self):
        from datetime import timedelta
        from .early_warning.research_contract import PREFIX,validate_snapshot
        if self.mapping_version.startswith(PREFIX):
            validate_snapshot(self)
            return
        from .early_warning.contract import CUTOFF_DAY, FEATURE_NAMES, validate_features, cutoff_boundary, MODEL_SHA256, CONTRACT_SHA256, MAPPING_VERSION, load_contract, outside_reference
        self.source_state.verify_integrity()
        if self.enrollment.gradebook_id!=self.source_state.gradebook_id:raise ValidationError('Student roster and source gradebook do not match.')
        if self.cutoff_date!=self.observation_start+timedelta(days=CUTOFF_DAY):raise ValidationError('Use the trained day-56 calendar cutoff.')
        if self.evaluation_context == 'DEMO_REPLAY':
            if not EarlyWarningDemoScenario.objects.filter(gradebook_id=self.enrollment.gradebook_id).exists():raise ValidationError('Historical replay is restricted to a registered DEMO class record.')
        elif self.evaluation_context != 'LIVE' or self.source_state.observed_at>cutoff_boundary(self.cutoff_date):raise ValidationError('The source was not observed by the cutoff.')
        if timezone.is_naive(self.created_at) or self.created_at<=cutoff_boundary(self.cutoff_date):raise ValidationError('Freeze inputs only after the complete observation window.')
        if (self.model_sha256,self.contract_sha256,self.mapping_version)!=(MODEL_SHA256,CONTRACT_SHA256,MAPPING_VERSION):raise ValidationError('Unknown model/mapping contract.')
        if not isinstance(self.features,dict) or set(self.features)!=set(FEATURE_NAMES):raise ValidationError('Snapshot requires exactly the seven submission-only inputs.')
        try:validate_features(self.features)
        except ValueError as error:raise ValidationError(str(error)) from error
        if not self.features['early_assessments_due'] or outside_reference(self.features,load_contract()):raise ValidationError('Unsupported or outside-reference features cannot be frozen for prediction.')
        members=self.source_state.payload.get('enrollments',[])
        if not any(member['id']==self.enrollment_id and member['student_id']==self.enrollment.student_id for member in members):
            raise ValidationError('Student was not in the verified cutoff roster.')


class EarlyWarningModelPrediction(ImmutableEvidence):
    snapshot = models.ForeignKey(EarlyWarningFeatureSnapshot,on_delete=models.PROTECT,related_name='research_predictions')
    model_sha256 = models.CharField(max_length=64)
    model_version = models.CharField(max_length=200)
    model_score = models.FloatField()
    threshold = models.FloatField()
    flagged = models.BooleanField()
    output = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now,editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='early_warning_research_predictions')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['snapshot','model_sha256'],name='unique_ew_snapshot_prediction')]

    def clean(self):
        import math
        self.snapshot.verify_integrity()
        from .early_warning.research_contract import PREFIX,validate_output as validate_research_output
        from .early_warning.worker import validate_output
        from .early_warning.contract import load_contract
        try:
            if self.snapshot.mapping_version.startswith(PREFIX):
                self.snapshot.clean();validate_research_output(self.output)
            else:validate_output(self.output,load_contract())
        except ValueError as error:raise ValidationError(str(error)) from error
        if self.model_sha256!=self.snapshot.model_sha256:raise ValidationError('Prediction model differs from the frozen input contract.')
        if not math.isfinite(self.model_score) or not 0<=self.model_score<=1 or not math.isfinite(self.threshold) or not 0<=self.threshold<=1:
            raise ValidationError('Invalid model score or threshold.')
        if self.flagged!=(self.model_score>=self.threshold):raise ValidationError('Prediction class and threshold do not agree.')
        from .early_warning.integrity import json_score_matches
        if not json_score_matches(self.model_score,self.output['uncalibrated_model_score']) or not json_score_matches(self.threshold,self.output['research_threshold']) or self.model_version!=self.output['model_version']:
            raise ValidationError('Stored result fields differ from the verified worker output.')
        if self.output.get('research_only') is not True or self.output.get('school_validated') is not False or self.output.get('automatic_school_action') is not False:
            raise ValidationError('Only explicitly labelled research outputs may be stored.')


class EarlyWarningDemoScenario(models.Model):
    gradebook = models.OneToOneField(Gradebook,on_delete=models.PROTECT,related_name='early_warning_demo')
    description = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)


class StudentGuardianContact(models.Model):
    student = models.OneToOneField(Student,on_delete=models.PROTECT,related_name='guardian_contact')
    guardian_name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=16)
    sms_consent = models.BooleanField(default=False)
    email = models.EmailField(blank=True)
    email_consent = models.BooleanField(default=False)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)


class GateOperator(models.Model):
    teacher = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gate_operator')
    is_active = models.BooleanField(default=True)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='assigned_gate_operators')
    updated_at = models.DateTimeField(auto_now=True)


class GateAttendance(models.Model):
    """Gate movements only; never a source of subject absence counts."""
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='gate_records')
    section = models.ForeignKey(ClassSection, on_delete=models.PROTECT, related_name='gate_records')
    attendance_date = models.DateField()
    time_in = models.DateTimeField()
    time_out = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gate_arrivals')
    time_out_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gate_departures', null=True, blank=True)

    class Meta:
        ordering = ['-attendance_date', 'student__last_name', 'student__first_name', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['student', 'attendance_date'], name='unique_gate_student_day'),
            models.CheckConstraint(condition=models.Q(time_out__isnull=True) | models.Q(time_out__gte=models.F('time_in')), name='gate_out_after_in'),
        ]


class GateEmailBudget(models.Model):
    day = models.DateField(primary_key=True)
    reserved = models.PositiveIntegerField(default=0)


class GateEmail(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'QUEUED', 'Queued'
        SENDING = 'SENDING', 'Sending'
        ACCEPTED = 'ACCEPTED', 'Accepted by email server'
        FAILED = 'FAILED', 'Rejected by email server'
        UNKNOWN = 'UNKNOWN', 'Delivery attempt unconfirmed'
        SKIPPED = 'SKIPPED', 'Not sent'
    attendance = models.ForeignKey(GateAttendance, on_delete=models.PROTECT, related_name='emails')
    kind = models.CharField(max_length=8, choices=[('time_in', 'Gate time-in'), ('time_out', 'Gate time-out')])
    recipient = models.EmailField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    error_code = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    attempted_at = models.DateTimeField(null=True, blank=True)

    @property
    def masked_recipient(self):
        local, separator, domain = self.recipient.partition('@')
        return local[:1] + '***@' + domain if separator else 'Not set'

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [models.UniqueConstraint(fields=['attendance', 'kind'], name='unique_gate_email_event')]


class InterventionCase(models.Model):
    class Status(models.TextChoices):
        OPEN = 'OPEN','For review'
        IN_PROGRESS = 'IN_PROGRESS','In progress'
        RESOLVED = 'RESOLVED','Resolved'
    prediction = models.OneToOneField(EarlyWarningModelPrediction,on_delete=models.PROTECT,related_name='intervention_case')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='academic_cases')
    status = models.CharField(max_length=16,choices=Status.choices,default=Status.OPEN)
    follow_up_on = models.DateField(null=True,blank=True)
    resolution = models.TextField(max_length=2000,blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering=['-created_at','-pk']


class InterventionFollowUp(models.Model):
    case = models.ForeignKey(InterventionCase,on_delete=models.PROTECT,related_name='follow_ups')
    status = models.CharField(max_length=16,choices=InterventionCase.Status.choices)
    note = models.TextField(max_length=2000)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=['-recorded_at','-pk']


class SmsNotification(models.Model):
    class Status(models.TextChoices):
        WAITING = 'WAITING','Waiting for SMS configuration'
        READY = 'READY','Ready to send'
        SENDING = 'SENDING','Sending'
        ACCEPTED = 'ACCEPTED','Accepted by provider'
        SENT = 'SENT','Sent to network'
        FAILED = 'FAILED','Failed'
        UNKNOWN = 'UNKNOWN','Delivery needs verification'
        SKIPPED = 'SKIPPED','No authorized recipient'
    event_key = models.CharField(max_length=160,unique=True)
    kind = models.CharField(max_length=20,choices=[('EARLY_WARNING','Academic follow-up'),('ATTENDANCE','Attendance'),('CONNECTION_TEST','Connection test')])
    prediction = models.ForeignKey(EarlyWarningModelPrediction,on_delete=models.PROTECT,null=True,blank=True,related_name='sms_notifications')
    attendance = models.ForeignKey(AttendanceRecord,on_delete=models.PROTECT,null=True,blank=True,related_name='sms_notifications')
    recipient = models.CharField(max_length=16,blank=True)
    body = models.CharField(max_length=480)
    is_test = models.BooleanField(default=True)
    status = models.CharField(max_length=16,choices=Status.choices,default=Status.WAITING)
    provider_id = models.CharField(max_length=100,blank=True)
    provider_status = models.CharField(max_length=30,blank=True)
    error_code = models.CharField(max_length=80,blank=True)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering=['-created_at','-pk']


class AttendanceDayReview(ImmutableEvidence):
    """Explicit school-day/roster review, separate from QR visit timestamps."""
    section = models.ForeignKey(ClassSection,on_delete=models.PROTECT,related_name='attendance_day_reviews')
    school_date = models.DateField()
    version = models.PositiveIntegerField()
    is_school_day = models.BooleanField()
    roster = models.JSONField(default=list)
    statuses = models.JSONField(default=dict)
    reason = models.CharField(max_length=1000)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='attendance_day_reviews')
    reviewed_at = models.DateTimeField(default=timezone.now,editable=False)

    class Meta:
        ordering=['-school_date','-version','-pk']
        constraints=[models.UniqueConstraint(fields=['section','school_date','version'],name='unique_attendance_review_version')]

    def clean(self):
        if timezone.is_naive(self.reviewed_at) or abs((timezone.now()-self.reviewed_at).total_seconds())>60:
            raise ValidationError('Record the review now; its recording time cannot be backdated.')
        if self.school_date>timezone.localdate():raise ValidationError('Review today or a previous date.')
        year=self.section.school_year
        if ((year.start_date and self.school_date<year.start_date) or
                (year.end_date and self.school_date>year.end_date)):
            raise ValidationError('The review date must fall within the school year.')
        if not self.reason.strip():raise ValidationError('Record the basis for this attendance review.')
        if (not isinstance(self.roster,list) or any(type(value) is not int or value<=0 for value in self.roster)
                or len(set(self.roster))!=len(self.roster)):
            raise ValidationError('Use distinct permanent Student IDs for the reviewed roster.')
        if not isinstance(self.statuses,dict) or set(self.statuses)!={str(value) for value in self.roster}:
            raise ValidationError('Review the same permanent students shown in this roster.')
        allowed={'PRESENT','ABSENT','UNKNOWN'} if self.is_school_day else {'UNKNOWN'}
        if any(value not in allowed for value in self.statuses.values()):
            raise ValidationError('Choose a supported attendance status; non-school days have no attendance counts.')
        if set(Student.objects.filter(pk__in=self.roster).values_list('pk',flat=True))!=set(self.roster):
            raise ValidationError('An attendance review refers to an unknown student.')
        if self.is_school_day:
            scanned=AttendanceRecord.objects.filter(student_id__in=self.roster,attendance_date=self.school_date).values_list('student_id',flat=True)
            if any(self.statuses[str(pk)]=='ABSENT' for pk in scanned):
                raise ValidationError('A student with saved QR attendance cannot be confirmed absent.')


class AcademicObservation(ImmutableEvidence):
    """Prospective numeric-grade evidence for the new prediction scope."""
    gradebook = models.ForeignKey(Gradebook,on_delete=models.PROTECT,related_name='academic_observations')
    book_version = models.PositiveIntegerField()
    payload = models.JSONField()
    payload_hash = models.CharField(max_length=64)
    observed_at = models.DateTimeField(default=timezone.now,editable=False)
    observed_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)

    class Meta:
        ordering=['-observed_at','-pk']
        indexes=[models.Index(fields=['gradebook','observed_at'],name='academic_observation_time')]

    def clean(self):
        from .early_warning.integrity import digest
        if timezone.is_naive(self.observed_at) or abs((timezone.now()-self.observed_at).total_seconds())>60:
            raise ValidationError('Capture the records now; observation time cannot be backdated.')
        if self.gradebook.created_at>self.observed_at:raise ValidationError('Observation cannot precede the class record.')
        if (not isinstance(self.payload,dict) or self.payload.get('gradebook_id')!=self.gradebook_id
                or self.payload.get('book_version')!=self.book_version or digest(self.payload)!=self.payload_hash):
            raise ValidationError('Academic observation does not match its source/version.')
