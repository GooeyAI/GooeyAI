from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("usage_costs", "0051_openrouter_gemini_asr_pricing"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="modelpricing",
            name="provider",
        ),
    ]
