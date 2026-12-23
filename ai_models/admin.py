from django import forms
from django.contrib import admin
from django.db import models
from django.utils.safestring import mark_safe

from ai_models.models import AIModelCreator, AIModelEndpoint, AIModelSpec
from bots.admin_links import list_related_html_url
from gooeysite.admin import GooeyModelAdmin
from gooeysite.custom_widgets import JSONEditorWidget
from usage_costs.admin import ModelPricingAdmin


@admin.register(AIModelEndpoint)
class AIModelEndpointAdmin(admin.ModelAdmin):
    list_display = ["name", "base_url", "secret_name"]
    list_select_related = ["api_key"]
    search_fields = ["name", "base_url"]
    fields = ["name", "base_url", "api_key"]

    @admin.display(description="API key")
    def secret_name(self, obj):
        return obj.api_key.name if obj.api_key_id else None

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "api_key":
            field.label_from_instance = lambda secret: secret.name
        return field

    def get_readonly_fields(self, request, obj=None):
        # Changing the destination must never redirect a stored key.
        return ["base_url"] if obj and obj.api_key_id else []


llm_fields = [
    "llm_context_window",
    "llm_max_output_tokens",
    "llm_is_chat_model",
    "llm_is_vision_model",
    "llm_is_thinking_model",
    "llm_supports_json",
    "llm_supports_temperature",
    "llm_supports_input_audio",
    "llm_is_audio_model",
]

av_fields = [
    "paid_only",
]


class AIModelSpecForm(forms.ModelForm):
    class Meta:
        model = AIModelSpec
        fields = "__all__"
        widgets = {
            "category": forms.Select(
                attrs={
                    "--hideshow-fields": ",".join(llm_fields + av_fields),
                    f"--show-on-{AIModelSpec.Categories.llm}": ",".join(llm_fields),
                    f"--show-on-{AIModelSpec.Categories.audio}": ",".join(av_fields),
                    f"--show-on-{AIModelSpec.Categories.video}": ",".join(av_fields),
                    f"--show-on-{AIModelSpec.Categories.image}": ",".join(av_fields),
                }
            ),
        }

    class Media:
        js = [
            "https://cdn.jsdelivr.net/gh/scientifichackers/django-hideshow@0.0.1/hideshow.js",
        ]


@admin.register(AIModelCreator)
class AIModelCreatorAdmin(GooeyModelAdmin):
    list_display = ["name", "priority", "photo", "website_url", "photo_url"]
    search_fields = ["name", "website_url", "photo_url"]
    readonly_fields = ["photo", "ai_models"]
    fields = ["name", "priority", "website_url", "photo_url", "photo", "ai_models"]

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(super().get_readonly_fields(request, obj))
        if obj:
            readonly_fields.append("name")
        return readonly_fields

    @admin.display(description="Photo")
    def photo(self, obj):
        if not obj:
            return ""
        return mark_safe(obj.html_icon(size="1.5rem"))

    @admin.display(description="AI Models")
    def ai_models(self, obj):
        if not obj:
            return ""
        return list_related_html_url(obj.ai_model_specs, show_add=False)


@admin.register(AIModelSpec)
class AIModelSpecAdmin(GooeyModelAdmin):
    form = AIModelSpecForm

    list_display = [
        "name",
        "label",
        "creator",
        "model_id",
        "region",
        "category",
        "priority",
        "is_featured",
        "paid_only",
        "is_deprecated",
        "redirect_to",
        "created_at",
        "updated_at",
    ]

    list_filter = [
        "category",
        "creator",
        "provider",
        "region",
        "zero_data_retention",
        "paid_only",
        "is_featured",
        "is_deprecated",
        "created_at",
        "updated_at",
    ]

    search_fields = ["name", "label", "model_id", "category", "creator__name"] + [
        f"pricing__{field}" for field in ModelPricingAdmin.search_fields
    ]
    autocomplete_fields = ["creator", "pricing", "redirect_to", "endpoint"]

    readonly_fields = [
        "created_at",
        "updated_at",
    ]

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(super().get_readonly_fields(request, obj))
        if obj:
            readonly_fields.append("name")
        return readonly_fields

    fieldsets = [
        (
            "Model Information",
            {
                "fields": [
                    "category",
                    "name",
                    "label",
                    "description",
                    "creator",
                    "model_id",
                    "priority",
                    "is_featured",
                    "schema",
                    "pricing",
                ]
            },
        ),
        (
            "Provider Settings",
            {
                "fields": [
                    "provider",
                    "region",
                    "zero_data_retention",
                    "is_deprecated",
                    "redirect_to",
                    "version",
                ]
            },
        ),
        (
            "Model Settings",
            {
                "fields": [
                    "paid_only",
                    "llm_context_window",
                    "llm_max_output_tokens",
                    "llm_is_chat_model",
                    "llm_is_vision_model",
                    "llm_is_thinking_model",
                    "llm_supports_json",
                    "llm_supports_temperature",
                    "llm_supports_input_audio",
                    "llm_is_audio_model",
                ]
            },
        ),
        (
            "API Settings",
            {
                "fields": [
                    "endpoint",
                ]
            },
        ),
        (
            "Timestamps",
            {
                "fields": [
                    "created_at",
                    "updated_at",
                ]
            },
        ),
    ]

    formfield_overrides = {
        models.JSONField: {"widget": JSONEditorWidget},
    }
