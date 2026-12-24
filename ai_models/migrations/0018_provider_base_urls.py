from django.db import migrations, models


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
    ]
