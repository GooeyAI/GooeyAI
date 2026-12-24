from django.db import migrations, models

OPENAI_CHAT = 1
ANTHROPIC_MESSAGES = 6
FIREWORKS = 8
MISTRAL = 9
OPENAI_REALTIME = 16
REQUESTY = 19

GOOGLE_PREFIX = "google/"

# these providers' clients expect another base url than OpenAI chat completions does
NAME_SUFFIXES = {
    OPENAI_REALTIME: " Realtime",
    ANTHROPIC_MESSAGES: " (Messages)",
    MISTRAL: " (Mistral SDK)",
}

NEW_NAMES = {
    "Anthropic": "Anthropic Chat Completions",
    "Anthropic (native)": "Anthropic Messages",
    "Google Gemini Chat": "Google Gemini Chat Completions",
    "Z.AI (GLM-5.3)": "Z.AI",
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


def rename_endpoints(apps, schema_editor):
    db_alias = schema_editor.connection.alias
    AIModelEndpoint = apps.get_model("ai_models", "AIModelEndpoint")
    AIModelSpec = apps.get_model("ai_models", "AIModelSpec")

    endpoints = AIModelEndpoint.objects.using(db_alias)
    for old_name, new_name in NEW_NAMES.items():
        endpoints.filter(name=old_name).update(name=new_name)

    # the same api and key as Z.AI, with the request path in its url
    zai = endpoints.filter(name="Z.AI").first()
    duplicate = endpoints.filter(name="Z.AI (GLM-5.1)").first()
    if not zai or not duplicate or zai.api_key_id != duplicate.api_key_id:
        return
    AIModelSpec.objects.using(db_alias).filter(endpoint=duplicate).update(endpoint=zai)
    duplicate.delete()


def use_openai_chat(apps, schema_editor):
    """Requesty and Fireworks are called with chat completions, the endpoint tells them apart."""
    db_alias = schema_editor.connection.alias
    AIModelSpec = apps.get_model("ai_models", "AIModelSpec")
    AIModelSpec.objects.using(db_alias).filter(
        provider__in=[FIREWORKS, REQUESTY]
    ).update(provider=OPENAI_CHAT)


def use_bare_gemini_model_ids(apps, schema_editor):
    """Google's own API takes gemini-3.5-flash, only gateways need google/gemini-3.5-flash."""
    db_alias = schema_editor.connection.alias
    AIModelSpec = apps.get_model("ai_models", "AIModelSpec")
    ModelPricing = apps.get_model("usage_costs", "ModelPricing")

    specs = AIModelSpec.objects.using(db_alias).filter(
        endpoint__base_url__startswith="https://generativelanguage.googleapis.com",
        model_id__startswith=GOOGLE_PREFIX,
    )
    for model_id in set(specs.values_list("model_id", flat=True)):
        bare_id = model_id.removeprefix(GOOGLE_PREFIX)
        specs.filter(model_id=model_id).update(model_id=bare_id)
        # costs are looked up by model id
        ModelPricing.objects.using(db_alias).filter(model_id=model_id).update(
            model_id=bare_id
        )


class Migration(migrations.Migration):
    dependencies = [
        ("ai_models", "0017_ai_model_endpoint"),
        ("usage_costs", "0051_openrouter_gemini_asr_pricing"),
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
                    (2, "Gemini GenerateContent"),
                    (6, "Anthropic Messages"),
                    (7, "Groq"),
                    (9, "Mistral AI"),
                    (11, "fal.ai"),
                    (15, "Modal"),
                    (5, "Azure Kubernetes Service"),
                ],
                default=15,
                help_text="The API this model is called with, which decides the client we use. The URL and key come from the endpoint.",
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
        migrations.RunPython(rename_endpoints, migrations.RunPython.noop),
        migrations.RunPython(use_openai_chat, migrations.RunPython.noop),
        migrations.RunPython(use_bare_gemini_model_ids, migrations.RunPython.noop),
    ]
