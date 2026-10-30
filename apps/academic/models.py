from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models


class SchoolYear(models.Model):
    name = models.CharField(max_length=20, unique=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=False)

    class Meta:
        ordering = ["-name"]

    def __str__(self):
        return self.name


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
