import { expect, it, vi } from "vitest";
import { fetchServerAPI } from "../../fetchServerAPI";
import { loadEcoCost } from "./ecoCost";

vi.mock("../../fetchServerAPI", () => ({ fetchServerAPI: vi.fn() }));

const empty = { eco_cost: null, costs: [], methodology_url: "" };
const url = "https://gooey.ai/bulk/?run_id=a&uid=b";

it("shares pending and empty results until the output changes", async () => {
  const fetch = vi.mocked(fetchServerAPI).mockResolvedValue(empty);
  const pending = loadEcoCost(url, "one");
  expect(loadEcoCost(url, "one")).toBe(pending);
  await pending;
  expect(await loadEcoCost(url, "one")).toBe(empty);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledWith("/__/bulk-eco-cost", {
    bulk_run_url: url,
  });
  await loadEcoCost(url, "two");
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("allows retry after a failed request", async () => {
  vi.mocked(fetchServerAPI)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(empty);
  await expect(loadEcoCost(url, "retry")).rejects.toThrow("offline");
  await expect(loadEcoCost(url, "retry")).resolves.toBe(empty);
});
