from django.db import migrations, models

OPENAI_REALTIME = 16
ANTHROPIC_MESSAGES = 6
MISTRAL = 9

# these providers' clients expect another base url than OpenAI chat completions does
NAME_SUFFIXES = {
    OPENAI_REALTIME: " Realtime",
    ANTHROPIC_MESSAGES: " (Messages)",
    MISTRAL: " (Mistral SDK)",
}


def set_provider_base_urls(apps, schema_editor):
    """Give models the base url their provider expects, splitting shared endpoints."""
    db_alias = schema_editor.connection.alias
    AIModelEndpoint = apps.get_model("ai_models", "AIModelEndpoint")
    AIModelSpec = apps.get_model("ai_models", "AIModelSpec")

    for endpoint in list(AIModelEndpoint.objects.using(db_alias).order_by("pk")):
        specs = AIModelSpec.objects.using(db_alias).filter(endpoint_id=endpoint.pk)
        providers = set(specs.values_list("provider", flat=True))
        for provider in sorted(providers & NAME_SUFFIXES.keys()):
            base_url = provider_base_url(provider, endpoint.base_url)
            if base_url == endpoint.base_url:
                continue
            if len(providers) == 1:
                endpoint.base_url = base_url
                endpoint.save(using=db_alias, update_fields=["base_url"])
                continue
            split = AIModelEndpoint.objects.using(db_alias).create(
                name=endpoint.name + NAME_SUFFIXES[provider],
                base_url=base_url,
                api_key_id=endpoint.api_key_id,
            )
            specs.filter(provider=provider).update(endpoint=split)


def provider_base_url(provider, base_url):
    if provider == OPENAI_REALTIME:
        return "wss://" + base_url.removeprefix("https://").rstrip("/") + "/realtime"
    # the Anthropic and Mistral clients add /v1 themselves
    return base_url.rstrip("/").removesuffix("/v1")


class Migration(migrations.Migration):
    dependencies = [
        ("ai_models", "0017_ai_model_endpoint"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aimodelspec",
            name="provider",
            field=models.IntegerField(
                choices=[
                    (1, "OpenAI Chat Completions"),
                    (16, "OpenAI Realtime"),
                    (17, "OpenAI Responses"),
                    (18, "LiteLLM Responses"),
                    (19, "Requesty"),
                    (4, "Azure OpenAI"),
                    (2, "Google Gemini"),
                    (3, "TogetherAI"),
                    (6, "Anthropic Messages"),
                    (7, "Groq"),
                    (8, "Fireworks AI"),
                    (9, "Mistral AI"),
                    (10, "sarvam.ai"),
                    (11, "fal.ai"),
                    (12, "Twilio"),
                    (13, "sea-lion.ai"),
                    (14, "PublicAI"),
                    (15, "Modal"),
                    (5, "Azure Kubernetes Service"),
                    (20, "Deepgram"),
                    (21, "Azure Speech"),
                    (22, "ElevenLabs"),
                    (23, "Intron"),
                    (25, "Lelapa AI"),
                    (28, "Replicate"),
                    (29, "OpenRouter"),
                    (30, "Sunbird AI"),
                ],
                default=15,
                help_text="The API provider for this model.",
            ),
        ),
        # realtime endpoints are wss://, which URLField rejects
        migrations.AlterField(
            model_name="aimodelendpoint",
            name="base_url",
            field=models.CharField(
                max_length=2048,
                help_text="In the form the model's provider expects, e.g. Anthropic Messages and Mistral AI take no /v1, OpenAI Realtime takes the full wss:// URL.",
            ),
        ),
        migrations.RunPython(set_provider_base_urls, migrations.RunPython.noop),
    ]
