from decimal import Decimal

from django.db import migrations

# values of ModelSku, ModelCategory and ModelProvider, frozen for this migration
AUDIO_SECONDS = 13
SPEECH_RECOGNITION = 7
GOOGLE, OPENROUTER, SUNBIRD = 2, 29, 30

# model_id, sku, model_name, USD, unit_quantity, category, provider, pricing_url, notes
PRICES = [
    (
        "gemini-transcribe-1",
        AUDIO_SECONDS,
        "Gemini Transcribe 1",
        "0.0032",
        60,
        SPEECH_RECOGNITION,
        GOOGLE,
        "https://ai.google.dev/gemini-api/docs/pricing",
        "Google's estimate for $1.25 / 1M audio and $7.50 / 1M text tokens",
    ),
    (
        "microsoft/mai-transcribe-2.5",
        AUDIO_SECONDS,
        "MAI-Transcribe 2.5",
        "0.1",
        3600,
        SPEECH_RECOGNITION,
        OPENROUTER,
        "https://openrouter.ai/microsoft/mai-transcribe-2.5",
        "$0.10 / hour",
    ),
    (
        "cohere/transcribe-2",
        AUDIO_SECONDS,
        "Cohere Transcribe 2",
        "0.0015",
        60,
        SPEECH_RECOGNITION,
        OPENROUTER,
        "https://openrouter.ai/cohere/transcribe-2",
        "$0.000025 / second",
    ),
    (
        "nvidia/nemotron-3.5-transcribe",
        AUDIO_SECONDS,
        "Nemotron 3.5 Transcribe",
        "0.002",
        60,
        SPEECH_RECOGNITION,
        OPENROUTER,
        "https://openrouter.ai/nvidia/nemotron-3.5-transcribe",
        "The most expensive host (DeepInfra); OpenRouter may route to one at half the price",
    ),
    (
        "sunflower-asr",
        AUDIO_SECONDS,
        "Sunflower ASR",
        "0.015",
        60,
        SPEECH_RECOGNITION,
        SUNBIRD,
        "https://api.sunbird.ai/api/billing/rates",
        "$0.015 / minute, from Sunbird's account price list",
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
        ("usage_costs", "0050_alter_modelpricing_provider"),
    ]

    operations = [
        # no reverse: deleting a pricing row deletes the usage costs recorded on it
        migrations.RunPython(add_pricing, migrations.RunPython.noop),
    ]
