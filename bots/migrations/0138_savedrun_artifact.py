import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("bots", "0137_botintegration_is_disabled"),
        ("files", "0005_rename_artifact_cloned_from_parent"),
    ]

    operations = [
        migrations.AddField(
            model_name="savedrun",
            name="artifact",
            field=models.ForeignKey(
                blank=True,
                default=None,
                help_text="The artifact this Ask Gooey turn made or edits",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="saved_runs",
                to="files.artifact",
            ),
        ),
    ]
