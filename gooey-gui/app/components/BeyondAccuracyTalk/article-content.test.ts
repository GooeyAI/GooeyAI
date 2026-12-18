import { describe, expect, it } from "vitest";
import {
  ecoContent,
  models,
  storyContent,
  talkSections,
} from "./article-content";

describe("Beyond Accuracy article", () => {
  it("defines unique anchors and short speaker notes", () => {
    expect(talkSections.map(({ id }) => id)).toEqual([
      "hero",
      "work",
      "measure",
      "ecocost",
      "sovereignty",
      "compare",
      "close",
    ]);
    for (const { id, notes } of talkSections) {
      expect(notes.length, id).toBeGreaterThanOrEqual(2);
      expect(notes.length, id).toBeLessThanOrEqual(4);
    }
  });

  it("leads with Agent and drops Doc Summary", () => {
    expect(storyContent.work.agent.title).toBe("Agent");
    expect(storyContent.work.cards.map(({ title }) => title)).toEqual([
      "Video Generation",
      "Evaluator",
    ]);
  });

  it("feeds the EcoCost widget with the published GPT-4o run", () => {
    const [gpt4o, oss] = ecoContent.examples;
    const model = gpt4o.eco_cost.models[0];
    expect([model.input_tokens, model.output_tokens]).toEqual([700, 300]);
    expect(gpt4o.eco_cost.energy_wh).toBeCloseTo(0.26, 2);
    expect(gpt4o.eco_cost.run_cost_usd).toBeCloseTo(0.00475, 5);
    expect(oss.eco_cost.run_cost_usd).toBeNull();
    for (const { id, eco_cost } of ecoContent.examples) {
      const { co2e_min, co2e_grams, co2e_max } = eco_cost;
      expect(co2e_min, id).toBeLessThan(co2e_grams);
      expect(co2e_max, id).toBeGreaterThan(co2e_grams);
    }
  });

  it("keeps a published source for every model and both deployment choices", () => {
    expect(models.map(({ id }) => id)).toEqual([
      "gpt-4o",
      "gpt-oss-20b",
      "indictrans2",
    ]);
    expect(
      models.filter(({ canSelfRun }) => canSelfRun).map(({ id }) => id)
    ).toEqual(["gpt-oss-20b", "indictrans2"]);
    for (const { source } of models) expect(source.url).toMatch(/^https:\/\//);
  });
});
