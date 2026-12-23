import html

from django.core.cache.backends.locmem import LocMemCache
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Case, F, Q, Value, When
from furl import furl

from ai_models.regions import Region, region_label
from bots.custom_fields import CustomURLField
from daras_ai_v2.preview_img import media_preview_img
from managed_secrets.models import ManagedSecret


class AIModelCreator(models.Model):
    name = models.TextField(unique=True)
    priority = models.IntegerField(
        default=1,
        help_text="Display priority for creator groups in model lists. Higher priority appears first; ties are sorted by creator name descending.",
    )
    photo_url = CustomURLField(blank=True, default="")
    website_url = CustomURLField(blank=True, default="")

    def __str__(self):
        return self.name

    def html_icon(self, size: str | None = None) -> str:
        src = self.photo_url
        if not src:
            return ""
        size = size or "1.1rem"
        src = media_preview_img(src, size="40x40") or src
        return f'<img src="{src}" alt="{html.escape(self.name)}" loading="lazy" decoding="async" style="height: {size}; width: {size};">'


class ModelProvider(models.IntegerChoices):
    openai = 1, "OpenAI"
    openai_audio = 16, "Openai Audio"
    openai_responses = 17, "OpenAI Responses"
    litellm_responses = 18, "LiteLLM Responses"
    requesty = 19, "Requesty"
    azure_openai = 4, "Azure OpenAI"
    google = 2, "Google"
    together_ai = 3, "TogetherAI"
    anthropic = 6, "Anthropic"
    groq = 7, "groq"
    fireworks = 8, "Fireworks AI"
    mistral = 9, "Mistral AI"
    sarvam = 10, "sarvam.ai"
    fal_ai = 11, "fal.ai"
    twilio = 12, "Twilio"
    sea_lion = 13, "sea-lion.ai"
    publicai = 14, "PublicAI"
    modal = 15, "Modal"
    aks = 5, "Azure Kubernetes Service"
    deepgram = 20, "Deepgram"
    azure_speech = 21, "Azure Speech"
    elevenlabs = 22, "ElevenLabs"
    intron = 23, "Intron"
    lelapa = 25, "Lelapa AI"
    replicate = 28, "Replicate"
    openrouter = 29, "OpenRouter"
    sunbird = 30, "Sunbird AI"


# Never put decrypted provider keys in Django's shared cache.
_llm_keys = LocMemCache("llm-endpoint-keys", {"TIMEOUT": 300})


class AIModelEndpoint(models.Model):
    name = models.CharField(max_length=150, unique=True)
    base_url = models.URLField(max_length=2048)
    api_key = models.ForeignKey(
        ManagedSecret,
        on_delete=models.PROTECT,
        related_name="ai_model_endpoints",
        limit_choices_to={"workspace__deleted__isnull": True},
        null=True,
        blank=True,
        help_text="Select a managed secret. Rotate it in its workspace settings.",
    )

    class Meta:
        verbose_name = "AI model endpoint"

    def __str__(self):
        return self.name

    def clean(self):
        try:
            url = furl(self.base_url)
        except ValueError:
            raise ValidationError({"base_url": "Enter a valid base URL."}) from None
        if (
            url.scheme != "https"
            or url.username is not None
            or url.query
            or url.fragment
        ):
            raise ValidationError(
                {
                    "base_url": "Use an HTTPS base URL without credentials, query or fragment."
                }
            )

    def openai_model_id(self, model_id: str) -> str:
        # Gateways like OpenRouter need the provider prefix. Google takes a bare ID.
        if self.gemini_api_base:
            return model_id.removeprefix("google/")
        return model_id

    @property
    def gemini_api_base(self) -> str | None:
        """Native Gemini REST base for a Google endpoint, including the API version."""
        url = self.base_url.rstrip("/").removesuffix("/openai")
        parsed = furl(url)
        if parsed.host != "generativelanguage.googleapis.com":
            return None
        if not parsed.path.segments:
            return url + "/v1beta"
        return url

    def get_api_key(self) -> str:
        if not self.api_key_id:
            raise ValueError("This AI model endpoint has no API key.")
        # Resolve through a fresh instance so the decrypted value is never attached
        # to a model spec. Workspace edits change updated_at on every rotation.
        secret = ManagedSecret.objects.only("external_id", "updated_at").get(
            pk=self.api_key_id,
            workspace__deleted__isnull=True,
        )
        cache_key = f"model-key:{secret.external_id}:{secret.updated_at.timestamp()}"
        value = _llm_keys.get(cache_key)
        if value is None:
            secret.load_value()
            value = secret.value
            if not value.strip():
                raise ValueError("The AI model endpoint API key is empty.")
            _llm_keys.set(cache_key, value)
        return value


# inside the Featured group a model's own priority decides the order; for every other
# model this collapses to one value, leaving the creator grouping below it untouched
FEATURED_PRIORITY = Case(When(is_featured=True, then="priority"), default=Value(0))


class AIModelSpecQuerySet(models.QuerySet):
    def order_for_frontend(self, *, selected_models: list[str] | str | None = None):
        return (
            self.exclude_deprecated(selected_models=selected_models)
            .select_related("creator")
            .order_by(
                "-is_featured",
                FEATURED_PRIORITY.desc(),
                F("creator__priority").desc(nulls_last=True),
                F("creator__name").desc(nulls_last=True),
                "-priority",
                "-label",
            )
        )

    def exclude_deprecated(self, *, selected_models: list[str] | str | None = None):
        q = Q(is_deprecated=False)
        if selected_models:
            if isinstance(selected_models, str):
                q |= Q(name=selected_models)
            else:
                q |= Q(name__in=selected_models)
        return self.filter(q)


class AIModelSpec(models.Model):
    class Categories(models.IntegerChoices):
        video = (1, "🎥 Video")
        audio = (2, "🎵 Audio")
        llm = (3, "💬 LLM")
        image = (4, "🖼️ Image")

    category = models.IntegerField(
        choices=Categories.choices,
        help_text="Model category: generates Audio, Video, etc.",
        null=True,
        default=Categories.video,
    )

    name = models.TextField(
        unique=True,
        help_text="The name of the model to be used in user-facing API calls. WARNING: Don't edit this field after it's been used in a workflow.",
    )
    label = models.TextField(
        help_text="The label of the model to be used in the UI.",
    )
    description = models.TextField(
        blank=True,
        default="",
        db_default="",
        help_text="A short description of the model, shown in the model picker's detail panel.",
    )
    creator = models.ForeignKey(
        "ai_models.AIModelCreator",
        on_delete=models.SET_NULL,
        related_name="ai_model_specs",
        null=True,
        blank=True,
        default=None,
    )
    model_id = models.TextField(
        help_text="The internal API provider / huggingface model id.",
    )
    schema = models.JSONField(
        help_text="The schema of the model parameters.", default=dict, blank=True
    )

    provider = models.IntegerField(
        choices=ModelProvider.choices,
        help_text="The API provider for this model.",
        default=ModelProvider.modal,
    )
    paid_only = models.BooleanField(default=False)
    priority = models.IntegerField(
        default=1,
        help_text="Display priority for models within the same creator group. Higher priority appears first; ties are sorted by label descending.",
    )
    is_featured = models.BooleanField(
        default=False,
        db_default=False,
        help_text='List this model above every creator group, under "Featured". '
        "It keeps its creator, so the detail panel still names the real maker.",
    )
    is_deprecated = models.BooleanField(default=False)
    redirect_to = models.ForeignKey(
        "ai_models.AIModelSpec",
        on_delete=models.SET_NULL,
        related_name="redirect_to_ai_model_specs",
        null=True,
        blank=True,
        default=None,
    )
    version = models.FloatField(default=1)

    endpoint = models.ForeignKey(
        AIModelEndpoint,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="models",
        help_text="Required for models that use a provider API key.",
    )
    # Existing clients still read these until their endpoints have been populated.
    api_key = models.TextField(
        blank=True,
        default="",
        editable=False,
        help_text="Deprecated. Use the endpoint’s managed secret instead.",
    )
    base_url = CustomURLField(
        blank=True,
        default="",
        editable=False,
        help_text="Deprecated. Use the endpoint’s base URL instead.",
    )
    region = models.TextField(
        choices=Region.db_choices(),
        blank=True,
        default="",
        db_default="",
        help_text="Where the model runs, e.g. eu-central-1 or eu. Blank means global. "
        "Specs with the same label are shown as one model with a card per region.",
    )
    zero_data_retention = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Turn on only after confirming neither the provider nor the router keeps prompts.",
    )

    llm_context_window = models.IntegerField(default=0, verbose_name="Context Window")
    llm_max_output_tokens = models.IntegerField(
        default=0, verbose_name="Max Output Tokens"
    )
    llm_is_chat_model = models.BooleanField(default=True, verbose_name="Chat Model")
    llm_is_vision_model = models.BooleanField(
        default=False, verbose_name="Vision Model"
    )
    llm_is_thinking_model = models.BooleanField(
        default=False, verbose_name="Thinking Model"
    )
    llm_supports_json = models.BooleanField(default=False, verbose_name="Supports JSON")
    llm_supports_temperature = models.BooleanField(
        default=True, verbose_name="Supports Temperature"
    )
    llm_supports_input_audio = models.BooleanField(
        default=False, verbose_name="Supports Input Audio"
    )
    llm_is_audio_model = models.BooleanField(default=False, verbose_name="Audio Model")

    pricing = models.ForeignKey(
        "usage_costs.ModelPricing",
        on_delete=models.SET_NULL,
        related_name="ai_model_specs",
        null=True,
        blank=True,
        default=None,
        help_text="The pricing of the model. Only for display purposes. "
        "The actual pricing lookup uses the model_id, so make sure the video model's model_id matches the pricing's model_id."
        "To setup a price multiplier, create a WorkflowMetadata for the workflow and set the price_multiplier field.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = AIModelSpecQuerySet.as_manager()

    class Meta:
        verbose_name = "AI Model Spec"

    def clean(self):
        errors = {}
        # Queue-backed AKS models have no provider HTTP endpoint.
        if (
            self.category == self.Categories.llm
            and not self.is_deprecated
            and self.provider != ModelProvider.aks
            and not self.endpoint_id
        ):
            errors["endpoint"] = "Select the endpoint for this model."
        # a redirect must not quietly move a regional run somewhere else
        if self.redirect_to and self.redirect_to.region != self.region:
            errors["redirect_to"] = "Must redirect to a model in the same region."
        # a deprecated target fails the run or chains into a loop
        elif self.redirect_to and self.redirect_to.is_deprecated:
            errors["redirect_to"] = "Must redirect to a model that isn't deprecated."
        if errors:
            raise ValidationError(errors)

    def display_html(self, icon_size: str | None = None) -> str:
        label = self.label
        if self.region:
            # specs that share a label differ only by region in flat lists
            label = f"{label} · {region_label(self.region)}"
        # labels and regions can come from Requesty's catalog
        label = html.escape(label)
        if not self.creator:
            return label
        creator_icon = self.creator.html_icon(size=icon_size)
        if not creator_icon:
            return label
        return (
            '<span style="display: inline-flex; align-items: center; gap: 0.55rem; vertical-align: -5px;">'
            f"{creator_icon}<span>{label}</span>"
            "</span>"
        )

    def __str__(self):
        return f"{self.label} ({self.model_id})"

    def is_openai_model(self):
        return self.creator and "openai" in self.creator.website_url

    def is_anthropic_model(self):
        return self.model_id.startswith("claude-") or (
            self.creator and "anthropic" in self.creator.website_url
        )

    def is_google_model(self):
        return (
            self.model_id.startswith("google/")
            or "gemini" in self.model_id.lower()
            or (self.creator and "google" in self.creator.website_url)
        )
