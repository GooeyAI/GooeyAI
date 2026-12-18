"""Writes the talk's EcoCost walkthrough data: one request, three grids.

Run with the ecocost version pinned in pyproject.toml:

    python gooey-gui/scripts/talk_ecocost_pipeline.py
"""

import importlib.metadata
import json
from pathlib import Path

import ecocost
from ecocost.loader import get_kb

MODEL = "claude-sonnet-5"
TOKENS = {"input_tokens": 700, "output_tokens": 300}
# grids of regions the model picker offers Claude Sonnet 5 in
REGIONS = {"mumbai": "IN", "virginia": "US-VA", "london": "GB"}
OUT = (
    Path(__file__).parent.parent
    / "app/components/BeyondAccuracyTalk/ecocost-pipeline.json"
)


def main():
    kb = get_kb()
    model = kb.models[MODEL]
    estimates = {
        name: ecocost.estimate(MODEL, region=grid, **TOKENS)
        for name, grid in REGIONS.items()
    }
    provider = kb.providers[estimates["mumbai"]["provider"]]
    hardware = kb.hardware["h100-sxm"]
    data = {
        "ecocost_version": importlib.metadata.version("ecocost"),
        "model": {"id": MODEL, "label": model.label},
        "tokens": TOKENS,
        "inputs": {
            "active_params_b": model.active_params_b.value,
            "active_params_b_min": model.active_params_b.min,
            "active_params_b_max": model.active_params_b.max,
            "h100_peak_flops": hardware.peak_dense_flops.value,
            "h100_tdp_w": hardware.tdp_w.value,
            "prefill_utilization": provider.prefill_utilization.value,
            "decode_utilization": provider.decode_utilization.value,
            "serving_overhead": provider.serving_overhead.value,
            "pue": provider.pue.value,
            "wue_l_per_kwh": provider.wue_l_per_kwh.value,
            "provider": provider.label,
        },
        "estimates": estimates,
    }
    OUT.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
