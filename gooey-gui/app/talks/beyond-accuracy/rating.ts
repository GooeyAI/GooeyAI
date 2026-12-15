import type { LangId, TalkModel, TaskId } from "./talk-content";
import { talk } from "./talk-content";

export type ModelRating = {
  quality: number;
  inrPer1k: number;
  whPer1k: number;
  stars: { quality: number; cost: number; energy: number; sovereignty: number };
  /** the four ratings' mean, unrounded, so ties sort sensibly */
  score: number;
  /** the label's headline stars */
  overall: number;
};

/** A model's AI label for a task and language: the figures and their 1-5 stars. */
export function rateModel(
  model: TalkModel,
  taskId: TaskId,
  lang: LangId
): ModelRating {
  const task =
    talk.sections.aiLabel.tasks.find((t) => t.id === taskId) ??
    talk.sections.aiLabel.tasks[0];
  const bands = talk.ratingBands;
  const quality = Math.round(model.quality[lang] * task.qualityFactor);
  const inrPer1k = model.inrPer1k * task.tokenFactor;
  const whPer1k = model.whPer1k * task.tokenFactor;
  const stars = {
    quality: starsAtLeast(quality, bands.quality),
    cost: starsAtMost(inrPer1k, bands.inrPer1k),
    energy: starsAtMost(whPer1k, bands.whPer1k),
    sovereignty: model.sovereignty,
  };
  const score =
    (stars.quality + stars.cost + stars.energy + stars.sovereignty) / 4;
  return {
    quality,
    inrPer1k,
    whPer1k,
    stars,
    score,
    overall: Math.round(score),
  };
}

/** Rupees, Indian digit grouping: ₹1,20,000. */
export function formatInr(inr: number) {
  return `₹${Math.round(inr).toLocaleString("en-IN")}`;
}

// higher is better: 5 stars at the first cut-off, 1 past the last
function starsAtLeast(value: number, cutoffs: readonly number[]) {
  const i = cutoffs.findIndex((c) => value >= c);
  return i === -1 ? 1 : 5 - i;
}

// lower is better
function starsAtMost(value: number, cutoffs: readonly number[]) {
  const i = cutoffs.findIndex((c) => value <= c);
  return i === -1 ? 1 : 5 - i;
}
