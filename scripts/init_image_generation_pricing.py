from daras_ai_v2.stable_diffusion import Text2ImgModels, Img2ImgModels
from usage_costs.models import ModelSku, ModelCategory, ModelProvider, ModelPricing


def run():
    # FLUX.1 Pro Kontext (fal.ai) - Per-image pricing (2.5x fal base price)
    image_generation_pricing_create(
        model_id="fal-ai/flux-pro/kontext",
        model_name=Img2ImgModels.flux_pro_kontext.name,
        unit_cost_text_input=None,  # No separate text input cost
        unit_cost_image_input=None,  # No separate image input cost
        unit_cost_output=0.10,  # $0.10 per image (10 credits at 100 credits per dollar)
        unit_quantity=1,  # 1 image
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/flux-pro/kontext",
        notes="Per-image pricing: $0.10 per generated image (2.5x base fal pricing)",
    )

    # GPT Image 1 (OpenAI) - Token-based pricing
    image_generation_pricing_create(
        model_id="gpt-image-1",
        model_name=Text2ImgModels.gpt_image_1.name,
        unit_cost_text_input=5.0,  # $5 per 1M tokens
        unit_cost_image_input=10.0,  # $10 per 1M tokens
        unit_cost_output=40.0,  # $40 per 1M tokens
        unit_quantity=1e6,  # 1 million tokens
        provider=ModelProvider.openai_chat,
        pricing_url="https://openai.com/api/pricing",
        notes="Token-based pricing: $5/1M text input tokens, $10/1M image input tokens, $40/1M output tokens",
    )

    # GPT Image 2.5 Sunburst (OpenAI) - Token-based pricing
    image_generation_pricing_create(
        model_id="gpt-image-2.5-sunburst",
        model_name=Text2ImgModels.gpt_image_2_5_sunburst.name,
        unit_cost_text_input=5.0,  # $5 per 1M tokens
        unit_cost_image_input=8.0,  # $8 per 1M tokens
        unit_cost_output=30.0,  # $30 per 1M tokens
        unit_quantity=1e6,  # 1 million tokens
        provider=ModelProvider.openai_chat,
        pricing_url="https://developers.openai.com/api/docs/pricing",
        notes="Token-based pricing: $5/1M text input tokens, $8/1M image input tokens, $30/1M image output tokens. Provider cached-input rates: $1.25/1M text, $2/1M image; cached usage is not tracked separately here",
    )

    # GPT Image 2.5 Flare (OpenAI) - Token-based pricing
    image_generation_pricing_create(
        model_id="gpt-image-2.5-flare",
        model_name=Text2ImgModels.gpt_image_2_5_flare.name,
        unit_cost_text_input=5.0,  # $5 per 1M tokens
        unit_cost_image_input=8.0,  # $8 per 1M tokens
        unit_cost_output=30.0,  # $30 per 1M tokens
        unit_quantity=1e6,  # 1 million tokens
        provider=ModelProvider.openai_chat,
        pricing_url="https://developers.openai.com/api/docs/pricing",
        notes="Token-based pricing: $5/1M text input tokens, $8/1M image input tokens, $30/1M image output tokens. Provider cached-input rates: $1.25/1M text, $2/1M image; cached usage is not tracked separately here",
    )

    # GPT Image 2 (OpenAI) - Token-based pricing
    image_generation_pricing_create(
        model_id="gpt-image-2",
        model_name=Text2ImgModels.gpt_image_2.name,
        unit_cost_text_input=5.0,  # $5 per 1M tokens
        unit_cost_image_input=10.0,  # $10 per 1M tokens
        unit_cost_output=40.0,  # $40 per 1M tokens
        unit_quantity=1e6,  # 1 million tokens
        provider=ModelProvider.openai_chat,
        pricing_url="https://openai.com/api/pricing",
        notes="Token-based pricing: $5/1M text input tokens, $10/1M image input tokens, $40/1M output tokens",
    )

    # GPT Image 1.5 (OpenAI) - Token-based pricing
    image_generation_pricing_create(
        model_id="gpt-image-1.5",
        model_name=Text2ImgModels.gpt_image_1_5.name,
        unit_cost_text_input=5.0,  # $5 per 1M tokens
        unit_cost_image_input=10.0,  # $10 per 1M tokens
        unit_cost_output=40.0,  # $40 per 1M tokens
        unit_quantity=1e6,  # 1 million tokens
        provider=ModelProvider.openai_chat,
        pricing_url="https://openai.com/api/pricing",
        notes="Token-based pricing: $5/1M text input tokens, $10/1M image input tokens, $40/1M output tokens",
    )

    # Nano Banana (Google) - Per-image pricing 8 credits per image
    image_generation_pricing_create(
        model_id="fal-ai/nano-banana",
        model_name=Text2ImgModels.nano_banana.name,
        unit_cost_text_input=None,
        unit_cost_image_input=None,
        unit_cost_output=0.08,
        unit_quantity=1,
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/nano-banana",
        notes="Per-image pricing: $0.08 per generated image (8 credits per image)",
    )

    image_generation_pricing_create(
        model_id="fal-ai/nano-banana/edit",
        model_name=Img2ImgModels.nano_banana.name,
        unit_cost_text_input=None,
        unit_cost_image_input=None,
        unit_cost_output=0.08,
        unit_quantity=1,
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/nano-banana/edit",
        notes="Per-image pricing: $0.08 per generated image (8 credits per image)",
    )

    # Nano Banana 2 (Google) - Per-image pricing $0.08 per image
    image_generation_pricing_create(
        model_id="fal-ai/nano-banana-2",
        model_name=Text2ImgModels.nano_banana_2.name,
        unit_cost_text_input=None,
        unit_cost_image_input=None,
        unit_cost_output=0.08,
        unit_quantity=1,
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/nano-banana-2",
        notes="Per-image pricing: $0.08 per generated image (8 credits per image). 0.5K=0.75x, 2K=1.5x, 4K=2x",
    )

    image_generation_pricing_create(
        model_id="fal-ai/nano-banana-2/edit",
        model_name=Img2ImgModels.nano_banana_2.name,
        unit_cost_text_input=None,
        unit_cost_image_input=None,
        unit_cost_output=0.08,
        unit_quantity=1,
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/nano-banana-2/edit",
        notes="Per-image pricing: $0.08 per generated image (8 credits per image). 0.5K=0.75x, 2K=1.5x, 4K=2x",
    )

    image_generation_pricing_create(
        model_id="fal-ai/nano-banana-pro",
        model_name=Text2ImgModels.nano_banana_pro.name,
        unit_cost_text_input=None,
        unit_cost_image_input=None,
        unit_cost_output=0.20,
        unit_quantity=1,
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/nano-banana-pro",
        notes="Per-image pricing: $0.20 per generated image (20 credits per image) , 4K outputs will be charged at double the standard rate",
    )

    image_generation_pricing_create(
        model_id="fal-ai/nano-banana-pro/edit",
        model_name=Img2ImgModels.nano_banana_pro.name,
        unit_cost_text_input=None,
        unit_cost_image_input=None,
        unit_cost_output=0.20,
        unit_quantity=1,
        provider=ModelProvider.fal_ai,
        pricing_url="https://fal.ai/models/fal-ai/nano-banana-pro/edit",
        notes="Per-image pricing: $0.20 per generated image (20 credits per image) , 4K outputs will be charged at double the standard rate",
    )


def image_generation_pricing_create(
    model_id: str,
    model_name: str,
    unit_cost_text_input: float | None,
    unit_cost_image_input: float | None,
    unit_cost_output: float,
    unit_quantity: int,
    provider: ModelProvider,
    pricing_url: str = "",
    notes: str = "",
):
    """
    Create pricing entries for image generation models.

    Args:
        model_id: The model identifier
        model_name: Display name of the model
        unit_cost_text_input: Cost per text input token/request (None if not supported)
        unit_cost_image_input: Cost per image input (None if not supported)
        unit_cost_output: Cost per image output generated
        unit_quantity: Quantity unit (typically 1 for image generation)
        provider: Model provider
        pricing_url: URL to pricing information
        notes: Additional notes about pricing
    """
    # Text Input pricing (for text-to-image generation) - only if supported
    if unit_cost_text_input is not None:
        obj, created = ModelPricing.objects.get_or_create(
            model_id=model_id,
            sku=ModelSku.llm_prompt,
            defaults=dict(
                model_name=model_name,
                unit_cost=unit_cost_text_input,
                unit_quantity=unit_quantity,
                category=ModelCategory.IMAGE_GENERATION,
                provider=provider,
                pricing_url=pricing_url,
                notes=notes,
            ),
        )
        if created:
            print(f"Created text input pricing: {obj}")

    # Image Input pricing (for image-to-image generation, editing) - only if supported
    if unit_cost_image_input is not None:
        obj, created = ModelPricing.objects.get_or_create(
            model_id=model_id,
            sku=ModelSku.input_image_tokens,
            defaults=dict(
                model_name=model_name,
                unit_cost=unit_cost_image_input,
                unit_quantity=unit_quantity,
                category=ModelCategory.IMAGE_GENERATION,
                provider=provider,
                pricing_url=pricing_url,
                notes=notes,
            ),
        )
        if created:
            print(f"Created image input pricing: {obj}")

    # Output pricing (for generated images) - always required
    obj, created = ModelPricing.objects.get_or_create(
        model_id=model_id,
        sku=ModelSku.output_image_tokens,
        defaults=dict(
            model_name=model_name,
            unit_cost=unit_cost_output,
            unit_quantity=unit_quantity,
            category=ModelCategory.IMAGE_GENERATION,
            provider=provider,
            pricing_url=pricing_url,
            notes=notes,
        ),
    )
    if created:
        print(f"Created output pricing: {obj}")
