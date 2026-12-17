import { fetchServerAPI } from "../../fetchServerAPI";
import type { BulkEcoCostReport } from "@gooey-types/bulk_eco_cost_props";

// Share pending requests across remounts and bound retained results.
const cache = new Map<string, Promise<BulkEcoCostReport | null>>();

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

async function fetchEcoCost(bulkRunUrl: string) {
  const result = await fetchServerAPI<{ eco_cost: BulkEcoCostReport | null }>(
    "/__/bulk-eco-cost",
    { bulk_run_url: bulkRunUrl }
  );
  return result.eco_cost;
}
