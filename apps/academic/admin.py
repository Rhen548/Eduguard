from django.contrib import admin
from .models import SchoolYear, GradeLevel, ClassSection, Student, Subject, TeachingAssignment, GradingPeriod


@admin.register(SchoolYear)
class SchoolYearAdmin(admin.ModelAdmin):
    list_display = ("name", "start_date", "end_date", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(GradeLevel)
class GradeLevelAdmin(admin.ModelAdmin):
    list_display = ("name", "level_order", "department")
    list_filter = ("department",)
    ordering = ("level_order",)


@admin.register(ClassSection)
class ClassSectionAdmin(admin.ModelAdmin):
    list_display = ("name", "grade_level", "school_year", "adviser")
    list_filter = ("grade_level", "school_year")
    search_fields = ("name", "adviser__username")


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("lrn", "last_name", "first_name", "section", "status")
    list_filter = ("status", "section__grade_level", "section__school_year")
    search_fields = ("lrn", "first_name", "middle_name", "last_name")


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_active")
    search_fields = ("code", "name")
    list_filter = ("is_active",)


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("teacher", "subject", "section", "is_active")
    list_filter = ("is_active", "section__school_year", "subject")
    search_fields = ("teacher__username", "subject__name", "section__name")


@admin.register(GradingPeriod)
class GradingPeriodAdmin(admin.ModelAdmin):
    list_display = ("name", "school_year", "order", "start_date", "end_date")
    list_filter = ("school_year",)
