"""Eco cost of a run, derived from its usage cost rows.

Nothing is stored. A UsageCost row already records the model and the token
count, which is everything `ecocost` needs, so the estimate is computed on
read. That keeps the schema free of ecocost while its methodology is still
moving, and lets `ecocost` live in its own repo as a plain dependency.
"""

from __future__ import annotations

import traceback
from collections import defaultdict

import ecocost
from django.db.models import Min, Sum
from ecocost.loader import get_kb
from ecocost.schema import Provider
from sentry_sdk import capture_exception

from ai_models.models import AIModelSpec, ModelProvider
from ai_models.regions import Region
from bots.models import SavedRun
from gooey_gui.types.eco_label_props import (
    EcoCostProps,
    EcoModelTokens,
    EcoRegionProps,
)

# a run is as sure as its least sure model
CONFIDENCE_LEVELS = ("high", "medium", "low")

# Who serves a Gooey model call, for ``ecocost.estimate``. ecocost resolves an
# endpoint from the hosts providers publish and a closed model's vendor itself;
# these are the open-model routes only Gooey knows (``get_openai_client`` in
# daras_ai_v2/language_model.py). Anything else gets ecocost's US defaults.
MODEL_PREFIX_TO_PROVIDER: tuple[tuple[str, str], ...] = (
    ("accounts/fireworks/", "fireworks"),
    ("mistral-", "mistral"),
    ("mistral/", "mistral"),  # litellm
    ("aisingapore/", "sea-lion"),
    ("AI71ai/", "modal"),
)


def run_eco_cost(sr: SavedRun) -> EcoCostProps | None:
    try:
        return run_eco_costs([sr.pk]).get(sr.pk)
    except Exception as e:
        capture_exception(e)
        traceback.print_exc()
    return None


def run_eco_costs(saved_run_ids: list[int]) -> dict[int, EcoCostProps]:
    """Load usage and model specs once, omitting runs without an estimate."""
    from usage_costs.models import ModelSku, UsageCost

    if not saved_run_ids:
        return {}

    token_kwarg = {
        ModelSku.llm_prompt: "input_tokens",
        ModelSku.llm_completion: "output_tokens",
        ModelSku.llm_cached_prompt: "cached_input_tokens",
        # cache writes are fresh input tokens
        ModelSku.llm_cache_write: "input_tokens",
    }
    by_run: dict[int, dict[str, dict[str, int]]] = {}
    model_ids = set()
    usage = (
        UsageCost.objects.filter(
            saved_run_id__in=saved_run_ids, pricing__sku__in=token_kwarg
        )
        .values_list("saved_run_id", "pricing__model_id", "pricing__sku")
        .annotate(total=Sum("quantity"))
        .alias(first_use=Min("created_at"))
        .order_by("first_use")
    )
    for run_pk, model_id, sku, quantity in usage:
        model_ids.add(model_id)
        tokens = by_run.setdefault(run_pk, {}).setdefault(model_id, defaultdict(int))
        tokens[token_kwarg[sku]] += int(quantity)
    if not by_run:
        return {}

    specs = {
        spec["model_id"]: spec
        for spec in AIModelSpec.objects.filter(model_id__in=model_ids)
        .order_by("-is_deprecated", "updated_at")
        .values("model_id", "label", "provider", "base_url", "region")
    }
    results = {}
    for run_pk, tokens_by_model in by_run.items():
        try:
            results[run_pk] = _estimate_run(tokens_by_model, specs)
        except Exception as e:
            # An unsupported model should only affect its own run.
            capture_exception(e)
            traceback.print_exc()
    return results


def _estimate_run(
    tokens_by_model: dict[str, dict[str, int]], specs: dict[str, dict]
) -> EcoCostProps:
    estimates: list[ecocost.EstimateResult] = []
    for model_id, tokens in tokens_by_model.items():
        # Usage records cached tokens separately, ecocost includes them in input.
        tokens["input_tokens"] += tokens["cached_input_tokens"]
        spec = specs.get(model_id) or {}
        provider_enum = spec and ModelProvider(spec["provider"]).name
        route = ecocost_route(
            provider_enum=provider_enum,
            model_id=model_id,
            base_url=spec.get("base_url") or None,
            region=spec.get("region") or "",
        )
        estimates.append(
            ecocost.estimate(ecocost_model(model_id, provider_enum), **route, **tokens)
        )

    return EcoCostProps(
        co2e_grams=sum(e["carbon"]["value"] for e in estimates),
        co2e_min=sum(e["carbon"]["min"] for e in estimates),
        co2e_max=sum(e["carbon"]["max"] for e in estimates),
        energy_wh=sum(e["energy"]["value"] for e in estimates),
        energy_wh_min=sum(e["energy"]["min"] for e in estimates),
        energy_wh_max=sum(e["energy"]["max"] for e in estimates),
        water_ml=sum(e["water"]["value"] for e in estimates),
        water_ml_min=sum(e["water"]["min"] for e in estimates),
        water_ml_max=sum(e["water"]["max"] for e in estimates),
        water_data_center_ml=sum(e["water"]["data_center"]["value"] for e in estimates),
        confidence=max(
            (e["confidence"]["level"] for e in estimates),
            key=CONFIDENCE_LEVELS.index,
        ),
        reasons=list(
            dict.fromkeys(r for e in estimates for r in e["confidence"]["reasons"])
        ),
        region=eco_region_props(max(estimates, key=lambda e: e["carbon"]["value"])),
        models=[
            EcoModelTokens(
                model_id=model_id,
                label=specs.get(model_id, {}).get("label") or model_id,
                input_tokens=tokens.get("input_tokens", 0),
                output_tokens=tokens.get("output_tokens", 0),
                cached_input_tokens=tokens.get("cached_input_tokens", 0),
            )
            for model_id, tokens in tokens_by_model.items()
        ],
    )


def co2e_grams_per_million_output(llm: AIModelSpec) -> float | None:
    """Grams CO2e per 1M output tokens of `llm`; None when there's no estimate."""
    try:
        provider_enum = ModelProvider(llm.provider).name
        route = ecocost_route(
            provider_enum=provider_enum,
            model_id=llm.model_id,
            base_url=llm.base_url or None,
            region=llm.region,
        )
        model = ecocost_model(llm.model_id, provider_enum)
        estimate = ecocost.estimate(model, **route, output_tokens=1_000_000)
    except (
        ecocost.UnknownModelError,
        ecocost.UnknownProviderError,
        ecocost.UnknownRegionError,
    ):
        return None
    except Exception as e:
        # an estimate must never break the editor it decorates
        capture_exception(e)
        return None
    return estimate["carbon"]["value"]


def ecocost_model(model_id: str, provider_enum: str | None) -> str:
    """The id ecocost knows: Requesty's bedrock/claude-sonnet-5@eu-central-1 is claude-sonnet-5."""
    if provider_enum != "requesty":
        return model_id
    return model_id.split("@", 1)[0].split("/", 1)[-1]


def ecocost_route(
    *,
    provider_enum: str | None,
    model_id: str,
    base_url: str | None = None,
    region: str = "",
) -> dict[str, str]:
    """Keyword arguments for ``ecocost.estimate`` naming who serves the call."""
    if provider_enum == "requesty":
        # the model runs at the host and region in its id, not at the router
        route = {}
        if model_id.startswith("vertex/"):
            route["provider"] = "google-vertex"
        info = Region.get_by_db_value(region)
        if info and info.eco_grid:
            route["region"] = info.eco_grid
        return route
    if base_url:
        return {"endpoint": base_url}
    if provider_enum == "aks":  # Gooey's own Azure cluster; ecocost has no record
        return {"provider": "unknown-us"}
    for prefix, provider in MODEL_PREFIX_TO_PROVIDER:
        if model_id.startswith(prefix):
            return {"provider": provider}
    return {}


def eco_region_props(estimate: ecocost.EstimateResult) -> EcoRegionProps:
    """The modal's region block, from one model's estimate."""
    kb = get_kb()
    grid = estimate["grid"]
    return EcoRegionProps(
        country_code=grid["country"],
        assumption=eco_assumption(estimate, kb.providers[estimate["provider"]]),
        gco2e_per_kwh=grid["carbon_intensity"]["value"],
        gco2e_per_kwh_min=grid["carbon_intensity"]["min"],
        gco2e_per_kwh_max=grid["carbon_intensity"]["max"],
        mix=dict(sorted(grid["mix"].items(), key=lambda kv: -kv[1])),
    )


def eco_assumption(estimate: ecocost.EstimateResult, provider: Provider) -> str | None:
    """The region tooltip; None when the provider pins its site."""
    reasons = estimate["confidence"]["reasons"]
    if "provider_unknown" in reasons:
        return "Provider unknown, US average is used"
    if provider.region_candidates or "region_assumed" in reasons:
        name = provider.label.split(" (")[0]
        return f"{name} doesn't disclose which data centre served it"
    return None
