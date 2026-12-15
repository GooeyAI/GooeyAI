from decimal import Decimal

from django.db import migrations

# values of ModelSku, ModelCategory and ModelProvider, frozen for this migration
CHARACTERS, AUDIO_SECONDS = 12, 13
SPEECH_RECOGNITION, TEXT_TO_SPEECH, TRANSLATION = 7, 8, 9
GOOGLE, SARVAM, OPENROUTER = 2, 10, 29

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
        "0.001",
        60,
        SPEECH_RECOGNITION,
        OPENROUTER,
        "https://openrouter.ai/nvidia/nemotron-3.5-transcribe",
        "The cheapest host; OpenRouter may route to one at twice the price",
    ),
    (
        "bulbul:v4-flash",
        CHARACTERS,
        "Bulbul v4 Flash",
        "22.73",
        1_000_000,
        TEXT_TO_SPEECH,
        SARVAM,
        "https://docs.sarvam.ai/api/getting-started/pricing",
        "INR 2.00 / 1K chars at INR 88 / USD",
    ),
    (
        "elevenlabs/eleven-v4",
        CHARACTERS,
        "Eleven v4",
        "80",
        1_000_000,
        TEXT_TO_SPEECH,
        OPENROUTER,
        "https://openrouter.ai/elevenlabs/eleven-v4",
        "",
    ),
    (
        "elevenlabs/eleven-v4-turbo",
        CHARACTERS,
        "Eleven v4 Turbo",
        "40",
        1_000_000,
        TEXT_TO_SPEECH,
        OPENROUTER,
        "https://openrouter.ai/elevenlabs/eleven-v4-turbo",
        "",
    ),
    (
        "google-translate-llm",
        CHARACTERS,
        "Google Translation LLM",
        "10",
        1_000_000,
        TRANSLATION,
        GOOGLE,
        "https://cloud.google.com/translate/pricing",
        "Charged for both the input and the output characters",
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
