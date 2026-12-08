from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("academic", "0002_student_section")]

    operations = [
        migrations.DeleteModel(name="StudentEnrollment"),
    ]
