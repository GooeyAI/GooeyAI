from django.db import migrations, models

OPENAI_CHAT = 1
FIREWORKS = 8
REQUESTY = 19


def use_openai_chat(apps, schema_editor):
    """Requesty and Fireworks are called with chat completions, the endpoint tells them apart."""
    db_alias = schema_editor.connection.alias
    AIModelSpec = apps.get_model("ai_models", "AIModelSpec")
    AIModelSpec.objects.using(db_alias).filter(
        provider__in=[FIREWORKS, REQUESTY]
    ).update(provider=OPENAI_CHAT)


class Migration(migrations.Migration):
    dependencies = [
        ("ai_models", "0019_bare_gemini_model_ids"),
    ]

    operations = [
        migrations.RunPython(use_openai_chat, migrations.RunPython.noop),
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
    ]
