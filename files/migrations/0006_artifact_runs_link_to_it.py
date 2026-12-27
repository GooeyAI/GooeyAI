from django.db import migrations


def link_runs_to_artifacts(apps, schema_editor):
    db_alias = schema_editor.connection.alias
    Artifact = apps.get_model("files", "Artifact")
    SavedRun = apps.get_model("bots", "SavedRun")

    for artifact in Artifact.objects.using(db_alias).all():
        run_ids = [artifact.builder_saved_run_id, artifact.created_by_run_id]
        SavedRun.objects.using(db_alias).filter(id__in=run_ids).update(
            artifact_id=artifact.id
        )


class Migration(migrations.Migration):
    # Postgres can't drop the columns in the transaction that wrote to the rows they
    # reference
    atomic = False

    dependencies = [
        ("bots", "0138_savedrun_artifact"),
        ("files", "0005_rename_artifact_cloned_from_parent"),
    ]

    operations = [
        migrations.RunPython(link_runs_to_artifacts, migrations.RunPython.noop),
        migrations.RemoveField(model_name="artifact", name="builder_saved_run"),
        migrations.RemoveField(model_name="artifact", name="created_by_run"),
    ]
