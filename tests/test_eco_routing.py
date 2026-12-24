import ecocost
import pytest

from usage_costs.eco import ecocost_route


@pytest.mark.parametrize(
    "is_aks,model_id,url,expected",
    [
        # Gooey's own routes for open models
        (
            False,
            "accounts/fireworks/models/deepseek-v4-pro-0813",
            None,
            "fireworks",
        ),
        (False, "mistral-small-2603", None, "mistral"),
        (False, "AI71ai/agrillm-Qwen3-30B-A3B", None, "modal"),
        # served from Gooey's own cluster, despite the prefix
        (True, "aisingapore/llama3-8b-cpt-sea-lionv2.1-instruct", None, "unknown-us"),
        # ecocost resolves a base_url host itself
        (
            False,
            "openai/gpt-oss-20b",
            "https://inference.api.nscale.com/v1",
            "nscale",
        ),
        (
            False,
            "qwen3.8-max",
            "https://ws-x.ap-southeast-1.maas.aliyuncs.com/v1",
            "alibaba-sg",
        ),
        # and infers a closed model's vendor
        (False, "claude-sonnet-5", None, "anthropic"),
        (False, "gpt-6-astra", None, "openai"),
        (False, "gemini-3.1-pro-preview", None, "google-vertex"),
        # anything else gets its US defaults
        (False, "meta-llama/Llama-3.3-70B-Instruct", None, "unknown-us"),
    ],
)
def test_ecocost_estimates_the_upstream_gooey_calls(is_aks, model_id, url, expected):
    route = ecocost_route(is_aks=is_aks, model_id=model_id, base_url=url)
    assert ecocost.estimate(model_id, output_tokens=1, **route)["provider"] == expected
