import { fetchServerAPI } from "../../fetchServerAPI";
import type {
  BulkEcoCostReport,
  BulkWorkflowCost,
} from "@gooey-types/bulk_eco_cost_props";

export type BulkCosts = {
  eco_cost: BulkEcoCostReport | null;
  costs: BulkWorkflowCost[];
  methodology_url: string;
};

// Share pending requests across remounts and bound retained results.
const cache = new Map<string, Promise<BulkCosts>>();

export function loadEcoCost(bulkRunUrl: string, cacheKey: string) {
  const cached = cache.get(cacheKey);
  if (cached) return cached;

  const request = fetchEcoCost(bulkRunUrl).catch((error) => {
    if (cache.get(cacheKey) === request) cache.delete(cacheKey);
    throw error;
  });
  if (cache.size >= 20) cache.delete(cache.keys().next().value!);
  cache.set(cacheKey, request);
  return request;
}

function fetchEcoCost(bulkRunUrl: string) {
  return fetchServerAPI<BulkCosts>("/__/bulk-eco-cost", {
    bulk_run_url: bulkRunUrl,
  });
}
