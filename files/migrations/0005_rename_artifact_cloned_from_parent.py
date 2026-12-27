import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("files", "0004_artifact"),
    ]

    operations = [
        migrations.RenameField(
            model_name="artifact",
            old_name="cloned_from",
            new_name="parent",
        ),
        migrations.AlterField(
            model_name="artifact",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="children",
                to="files.artifact",
            ),
        ),
    ]
