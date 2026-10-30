from django.db import migrations, models
import django.db.models.deletion


def copy_sections(apps, schema_editor):
    Student = apps.get_model("prototype", "Student")
    StudentEnrollment = apps.get_model("prototype", "StudentEnrollment")
    alias = schema_editor.connection.alias

    records = list(
        StudentEnrollment.objects.using(alias)
        .order_by("student_id", "id")
        .values_list("student_id", "section_id")
    )
    assignments = {}
    conflicts = set()

    for student_id, section_id in records:
        if student_id in assignments and assignments[student_id] != section_id:
            conflicts.add(student_id)
        else:
            assignments[student_id] = section_id

    if conflicts:
        raise RuntimeError(
            "Cannot safely migrate multiple class sections for student IDs: "
            + ", ".join(map(str, sorted(conflicts)))
            + ". Resolve these records before proceeding; nothing was copied."
        )

    for student_id, section_id in assignments.items():
        Student.objects.using(alias).filter(pk=student_id).update(
            section_id=section_id
        )


def reverse_copy(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("prototype", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="student",
            name="section",
            field=models.ForeignKey(
                to="prototype.classsection",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="students",
                null=True,
                blank=True,
            ),
        ),
        migrations.RunPython(copy_sections, reverse_code=migrations.RunPython.noop),
    ]
