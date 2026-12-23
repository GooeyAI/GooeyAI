from django.db import migrations

PREFIX = "google/"


def use_bare_gemini_model_ids(apps, schema_editor):
    """Google's own API takes gemini-3.5-flash, only gateways need google/gemini-3.5-flash."""
    db_alias = schema_editor.connection.alias
    AIModelSpec = apps.get_model("ai_models", "AIModelSpec")
    ModelPricing = apps.get_model("usage_costs", "ModelPricing")

    specs = AIModelSpec.objects.using(db_alias).filter(
        endpoint__base_url__startswith="https://generativelanguage.googleapis.com",
        model_id__startswith=PREFIX,
    )
    for model_id in set(specs.values_list("model_id", flat=True)):
        bare_id = model_id.removeprefix(PREFIX)
        specs.filter(model_id=model_id).update(model_id=bare_id)
        # costs are looked up by model id
        ModelPricing.objects.using(db_alias).filter(model_id=model_id).update(
            model_id=bare_id
        )


class Migration(migrations.Migration):
    dependencies = [
        ("ai_models", "0018_provider_base_urls"),
        ("usage_costs", "0051_openrouter_gemini_asr_pricing"),
    ]

    operations = [
        migrations.RunPython(use_bare_gemini_model_ids, migrations.RunPython.noop),
    ]
