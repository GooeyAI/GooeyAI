from decimal import Decimal

from django.db import migrations

# values of ModelSku, ModelCategory and ModelProvider, frozen for this migration
AUDIO_SECONDS, CHARACTERS = 13, 12
SPEECH_RECOGNITION, TRANSLATION = 7, 9
SARVAM, ELEVENLABS = 10, 22

# model_id, sku, model_name, USD, unit_quantity, category, provider, pricing_url, notes
PRICES = [
    (
        "saaras:v4",
        AUDIO_SECONDS,
        "Saaras v4",
        "0.0056",
        60,
        SPEECH_RECOGNITION,
        SARVAM,
        "https://docs.sarvam.ai/api/getting-started/pricing",
        "INR 0.49 / min at INR 88 / USD",
    ),
    (
        "scribe_v3",
        AUDIO_SECONDS,
        "Scribe v3",
        "0.0033",
        60,
        SPEECH_RECOGNITION,
        ELEVENLABS,
        "https://elevenlabs.io/pricing/api",
        "$0.20 / hour",
    ),
    (
        "sarvam-translate:v1",
        CHARACTERS,
        "Sarvam Translate v1",
        "22.73",
        1_000_000,
        TRANSLATION,
        SARVAM,
        "https://docs.sarvam.ai/api/getting-started/pricing",
        "INR 2.00 / 1K chars at INR 88 / USD",
    ),
]


def add_pricing(apps, schema_editor):
    db_alias = schema_editor.connection.alias
    ModelPricing = apps.get_model("usage_costs", "ModelPricing")
    for (
        model_id,
        sku,
        name,
        cost,
        unit_quantity,
        category,
        provider,
        url,
        notes,
    ) in PRICES:
        ModelPricing.objects.using(db_alias).update_or_create(
            model_id=model_id,
            sku=sku,
            defaults=dict(
                model_name=name,
                unit_cost=Decimal(cost),
                unit_quantity=unit_quantity,
                category=category,
                provider=provider,
                pricing_url=url,
                notes=notes,
            ),
        )


class Migration(migrations.Migration):
    dependencies = [
        ("usage_costs", "0048_translation_pricing"),
    ]

    operations = [
        # no reverse: deleting a pricing row deletes the usage costs recorded on it
        migrations.RunPython(add_pricing, migrations.RunPython.noop),
    ]
