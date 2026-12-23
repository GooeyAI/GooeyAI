"""Resolve managed endpoints for model requests."""

from ai_models.models import AIModelEndpoint, AIModelSpec
from daras_ai_v2.exceptions import UserError


def get_llm_endpoint(spec: AIModelSpec) -> AIModelEndpoint:
    if not spec.endpoint_id:
        raise UserError(f"Configure an endpoint for {spec.name}.")
    return spec.endpoint


def endpoint_for_model_id(
    model_id: str, *, providers, prefixes=(), chat_only: bool = True
) -> AIModelEndpoint:
    specs = AIModelSpec.objects.filter(
        category=AIModelSpec.Categories.llm,
        model_id__in=[model_id, *(prefix + model_id for prefix in prefixes)],
        is_deprecated=False,
        provider__in=providers,
        llm_is_audio_model=False,
    )
    if chat_only:
        specs = specs.filter(llm_is_chat_model=True)
    # A provider ID alone cannot disambiguate different regional endpoints.
    ids = set(specs.values_list("endpoint_id", flat=True))
    if len(ids) != 1 or None in ids:
        raise UserError("No unambiguous endpoint for this model ID.")
    return AIModelEndpoint.objects.get(pk=ids.pop())
