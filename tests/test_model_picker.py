from unittest.mock import MagicMock

import ecocost
import gooey_gui as gui
from starlette.testclient import TestClient

from ai_models.models import AIModelEndpoint, AIModelCreator, AIModelSpec, ModelProvider
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.language_model_settings_widgets import (
    _llm_prices_per_million,
    language_model_picker,
    llm_picker_options,
)
from gooey_gui.core.renderer import NestingCtx, RenderTreeNode
from server import app
from usage_costs.eco import co2e_grams_per_million_output
from usage_costs.models import ModelCategory, ModelPricing, ModelSku

client = TestClient(app)


def test_picker_trigger_and_options(transactional_db):
    for name, priority, is_deprecated in [
        ("first", 2, False),
        ("second", 1, False),
        ("retired", 0, True),
    ]:
        AIModelSpec.objects.create(
            category=AIModelSpec.Categories.llm,
            name=name,
            label=name,
            model_id=name,
            provider=ModelProvider.openai_chat,
            priority=priority,
            is_deprecated=is_deprecated,
        )

    # an unknown pick falls back to the first model, and the form follows
    gui.session_state.clear()
    gui.session_state["selected_model"] = "gone"
    root = RenderTreeNode("root")
    with NestingCtx(root):
        language_model_picker()
    assert root.to_dict()["children"][0]["props"]["selected"]["name"] == "first"
    assert gui.session_state["selected_model"] == "first"

    # a deprecated pick stays listed, so the dialog can still show it
    assert _picker_option_names("retired") == ["first", "second", "retired"]
    assert _picker_option_names(None) == ["first", "second"]


def test_picker_groups_creators_a_to_z(transactional_db):
    creators = {
        name: AIModelCreator.objects.create(name=name)
        for name in ["xAI", "Anthropic", "meta"]
    }
    for name, creator, priority in [
        ("grok", "xAI", 1),
        ("no_creator", None, 1),
        ("llama", "meta", 1),
        ("haiku", "Anthropic", 1),
        ("opus", "Anthropic", 2),
    ]:
        AIModelSpec.objects.create(
            category=AIModelSpec.Categories.llm,
            name=name,
            label=name,
            model_id=name,
            provider=ModelProvider.openai_chat,
            creator=creator and creators[creator],
            priority=priority,
        )

    # case-insensitive A→Z by creator, models without one last, and within a
    # creator, higher priority first
    assert _picker_option_names(None) == [
        "opus",
        "haiku",
        "llama",
        "grok",
        "no_creator",
    ]


def test_picker_leads_with_featured_models(transactional_db):
    creators = {
        name: AIModelCreator.objects.create(name=name)
        for name in ["OpenAI", "Anthropic", "Google"]
    }
    for name, creator, is_featured, priority in [
        ("gemini", "Google", True, 5),
        ("sonnet", "Anthropic", True, 3),
        ("gpt_mini", "OpenAI", True, 1),
        ("opus", "Anthropic", False, 1),
        # a high priority must not lift an unfeatured model out of its creator group
        ("gpt", "OpenAI", False, 9),
    ]:
        AIModelSpec.objects.create(
            category=AIModelSpec.Categories.llm,
            name=name,
            label=name,
            model_id=name,
            provider=ModelProvider.openai_chat,
            creator=creators[creator],
            is_featured=is_featured,
            priority=priority,
        )

    options = llm_picker_options(None)
    # featured lead in their own priority order, whoever made them; the rest group by
    # creator A→Z as before
    assert [o.name for o in options] == [
        "gemini",
        "sonnet",
        "gpt_mini",
        "opus",
        "gpt",
    ]
    # featuring a model must not cost it its maker, so "Made by" still names one
    assert [(o.name, o.creator) for o in options if o.featured] == [
        ("gemini", "Google"),
        ("sonnet", "Anthropic"),
        ("gpt_mini", "OpenAI"),
    ]
    # the shared v1 ordering leads with them too, in its own Z→A creator order
    specs = AIModelSpec.objects.order_for_frontend()
    assert [s.name for s in specs] == [
        "gemini",
        "sonnet",
        "gpt_mini",
        "gpt",
        "opus",
    ]


def test_picker_options_carry_descriptions(transactional_db):
    for name, description in [("described", "Fast and cheap."), ("plain", "")]:
        AIModelSpec.objects.create(
            category=AIModelSpec.Categories.llm,
            name=name,
            label=name,
            model_id=name,
            provider=ModelProvider.openai_chat,
            description=description,
        )

    r = client.post(get_route_path(llm_picker_options), json={"selected": None})
    r.raise_for_status()
    assert {o["name"]: o["description"] for o in r.json()} == {
        "described": "Fast and cheap.",
        "plain": "",
    }


def test_picker_resets_a_deprecated_effort(transactional_db):
    AIModelSpec.objects.create(
        category=AIModelSpec.Categories.llm,
        name="thinker",
        label="thinker",
        model_id="thinker",
        provider=ModelProvider.openai_chat,
        llm_is_thinking_model=True,
    )
    # as v1's selectbox did: a retired effort is saved as the default, a live one kept
    for effort, expected in [("minimal", None), ("high", "high"), (None, None)]:
        gui.session_state.clear()
        gui.session_state.update(selected_model="thinker", reasoning_effort=effort)
        with NestingCtx(RenderTreeNode("root")):
            language_model_picker()
        assert gui.session_state["reasoning_effort"] == expected


def test_co2e_grams_per_million_output():
    per_input = ecocost.estimate("gpt-4o", input_tokens=1_000_000)["carbon"]["value"]
    # decoding costs more than prefill, so estimating input tokens by mistake fails here
    gpt_4o = AIModelSpec(model_id="gpt-4o", provider=ModelProvider.openai_chat)
    assert co2e_grams_per_million_output(gpt_4o) > per_input
    unknown = AIModelSpec(model_id="not-a-model", provider=ModelProvider.openai_chat)
    assert co2e_grams_per_million_output(unknown) is None


def test_options_survive_a_failed_estimate(transactional_db, monkeypatch):
    monkeypatch.setattr(
        "usage_costs.eco.ecocost.estimate", MagicMock(side_effect=RuntimeError)
    )
    AIModelSpec.objects.create(
        category=AIModelSpec.Categories.llm,
        name="no_estimate",
        label="No estimate",
        model_id="gpt-4o",
        provider=ModelProvider.openai_chat,
    )
    r = client.post(get_route_path(llm_picker_options), json={"selected": None})
    assert r.status_code == 200
    assert [(o["name"], o["co2e"]) for o in r.json()] == [("no_estimate", None)]


def test_picker_loads_endpoints_with_the_models(
    transactional_db, django_assert_num_queries
):
    AIModelSpec.objects.all().delete()
    endpoint = AIModelEndpoint.objects.create(
        name="shared", base_url="https://api.openai.com/v1"
    )
    for i in range(9):
        AIModelSpec.objects.create(
            name=f"shared_{i}",
            label=f"Shared {i}",
            model_id=f"shared-{i}",
            category=AIModelSpec.Categories.llm,
            endpoint=endpoint,
        )
    with django_assert_num_queries(2):  # the models and their prices
        assert len(llm_picker_options(selected=None)) == 9


def test_llm_prices_per_million(transactional_db):
    for model_id, sku, unit_cost, unit_quantity in [
        ("priced", ModelSku.llm_prompt, 1.25, 1_000_000),
        ("priced", ModelSku.llm_completion, 0.00001, 1),
        # no completion price: a one-sided range would read as free output
        ("prompt_only", ModelSku.llm_prompt, 3, 1_000_000),
    ]:
        ModelPricing.objects.create(
            model_id=model_id,
            sku=sku,
            unit_cost=unit_cost,
            unit_quantity=unit_quantity,
            category=ModelCategory.LLM,
            model_name=model_id,
        )
    llms = [
        AIModelSpec(model_id=model_id)
        for model_id in ["priced", "prompt_only", "unpriced"]
    ]

    assert _llm_prices_per_million(llms) == {"priced": "$1.25 · $10"}


def test_picker_groups_regions_by_label(transactional_db):
    for name, label, region, provider, is_deprecated in [
        ("flash", "Gemini Flash", "", ModelProvider.gemini, False),
        (
            "flash_eu_de",
            "Gemini Flash",
            "eu-central-1",
            ModelProvider.openai_chat,
            False,
        ),
        (
            "flash_eu_be",
            "Gemini Flash",
            "europe-west1",
            ModelProvider.openai_chat,
            False,
        ),
        # synced but not turned on
        ("flash_us", "Gemini Flash", "us-central1", ModelProvider.openai_chat, True),
        ("glm_eu", "GLM 5.2", "eu", ModelProvider.openai_chat, False),
        ("other", "Other", "", ModelProvider.openai_chat, False),
    ]:
        AIModelSpec.objects.create(
            category=AIModelSpec.Categories.llm,
            name=name,
            label=label,
            model_id=name,
            provider=provider,
            region=region,
            is_deprecated=is_deprecated,
        )

    AIModelSpec.objects.create(
        category=AIModelSpec.Categories.llm,
        name="private",
        label="Private",
        model_id="private",
        zero_data_retention=True,
    )

    options = {o.label: o for o in llm_picker_options(None)}
    assert set(options) == {"Gemini Flash", "GLM 5.2", "Other", "Private"}
    flash = options["Gemini Flash"]
    # the global spec leads; picking a card saves that region's spec
    assert flash.name == "flash"
    assert [(r.name, r.label, r.area) for r in flash.regions] == [
        ("flash", "Global", None),
        ("flash_eu_be", "EU · Belgium", "EU"),
        ("flash_eu_de", "EU · Frankfurt", "EU"),
    ]
    # a model that only runs in one region still shows it
    assert [r.label for r in options["GLM 5.2"].regions] == ["EU"]
    assert options["Other"].regions == []
    # a global model with ZDR gets a card, so the ZDR filter can find it
    assert [(r.label, r.zero_data_retention) for r in options["Private"].regions] == [
        ("Global", True)
    ]

    # a saved region keeps its own spec, shown under its model on the trigger
    gui.session_state.clear()
    gui.session_state["selected_model"] = "flash_eu_de"
    root = RenderTreeNode("root")
    with NestingCtx(root):
        language_model_picker()
    selected = root.to_dict()["children"][0]["props"]["selected"]
    assert selected["name"] == "flash" and len(selected["regions"]) == 3
    assert gui.session_state["selected_model"] == "flash_eu_de"


def _picker_option_names(selected: str | None) -> list[str]:
    # the body the dialog's fetchServerAPI sends
    r = client.post(get_route_path(llm_picker_options), json={"selected": selected})
    r.raise_for_status()
    return [option["name"] for option in r.json()]
