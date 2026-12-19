from django.db import models

from bots.custom_fields import CustomURLField
from ai_models.models import ModelProvider

max_digits = 15
decimal_places = 10


class UsageCost(models.Model):
    saved_run = models.ForeignKey(
        "bots.SavedRun", on_delete=models.CASCADE, related_name="usage_costs"
    )
    pricing = models.ForeignKey(
        "usage_costs.ModelPricing", on_delete=models.CASCADE, related_name="usage_costs"
    )

    quantity = models.DecimalField(max_digits=20, decimal_places=10)
    unit_cost = models.DecimalField(
        max_digits=max_digits,
        decimal_places=decimal_places,
        help_text="The cost per unit, recorded at the time of the usage.",
    )
    unit_quantity = models.PositiveIntegerField(
        help_text="The quantity of the unit (e.g. 1000 tokens), recorded at the time of the usage."
    )

    dollar_amount = models.DecimalField(
        max_digits=max_digits,
        decimal_places=decimal_places,
        help_text="The dollar amount, calculated as unit_cost x quantity / unit_quantity.",
    )

    notes = models.TextField(default="", blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.saved_run} - {self.pricing} - {self.quantity}"


class ModelCategory(models.IntegerChoices):
    LLM = 1, "LLM"
    SELF_HOSTED = 2, "Self-Hosted"
    IMAGE_GENERATION = 3, "Image Generation"
    IVR = 4, "IVR"
    VIDEO_GENERATION = 5, "Video Generation"
    AUDIO_GENERATION = 6, "Audio Generation"
    SPEECH_RECOGNITION = 7, "Speech Recognition"
    TEXT_TO_SPEECH = 8, "Text to Speech"
    TRANSLATION = 9, "Translation"


class ModelSku(models.IntegerChoices):
    llm_prompt = 1, "LLM Prompt (Text)"
    llm_completion = 2, "LLM Completion"

    gpu_ms = 3, "GPU Milliseconds"

    input_image_tokens = 5, "Image Prompt"
    output_image_tokens = 6, "Image Generation (Output)"

    ivr_call = 7, "IVR Call"
    video_generation = 8, "Video Generation"
    fal_billable_units = 9, "Fal Billable Units"

    llm_cached_prompt = 10, "LLM Prompt (Cached)"
    llm_cache_write = 11, "LLM Prompt (Cache Write)"

    # priced per minute (unit_quantity 60), recorded in seconds of input audio
    audio_seconds = 13, "Audio Seconds"
    # priced per 1M characters, recorded in characters sent to the provider
    characters = 12, "Characters"


class ModelPricing(models.Model):
    model_name = models.CharField(
        max_length=255,
        help_text="The name of the model. Must match the name of the AI Model",
    )
    model_id = models.TextField(
        help_text="The model ID. Model ID + SKU should be unique together."
    )
    sku = models.IntegerField(
        choices=ModelSku.choices,
        help_text="The model's SKU. Model ID + SKU should be unique together.",
    )

    unit_cost = models.DecimalField(
        max_digits=max_digits,
        decimal_places=decimal_places,
        help_text="The cost per unit (in dollars).",
    )
    unit_quantity = models.PositiveIntegerField(
        help_text="The quantity of the unit. (e.g. 1000 tokens)", default=1
    )

    category = models.IntegerField(
        choices=ModelCategory.choices,
        help_text="The category of the model. Only used for Display purposes.",
    )
    provider = models.IntegerField(
        choices=ModelProvider.choices,
        help_text="The provider of the model. Only used for Display purposes.",
    )

    notes = models.TextField(
        default="",
        blank=True,
        help_text="Any notes about the pricing. (e.g. how the pricing was calculated)",
    )
    pricing_url = CustomURLField(
        default="", blank=True, help_text="The URL of the pricing."
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ["model_id", "sku"]
        indexes = [
            models.Index(fields=["model_id", "sku"]),
        ]

    def __str__(self):
        return f"{self.get_provider_display()} / {self.model_name or self.model_id} / {self.get_sku_display()}"
