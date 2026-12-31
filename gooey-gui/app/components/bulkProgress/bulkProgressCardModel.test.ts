import { describe, expect, it } from "vitest";

import type { BulkProgressSnapshot } from "./bulkProgress.types";
import { buildCardModel } from "./bulkProgressCardModel";

describe("the resume button", () => {
  it("retries the failed runs of a completed run", () => {
    expect(resumeLabel({ run_state: "complete", failed_unit_runs: 2 })).toBe(
      "Retry 2 failed"
    );
    expect(resumeLabel({ run_state: "complete" })).toBeNull();
  });

  it("retries failed evals once all the runs have succeeded", () => {
    expect(resumeLabel({ run_state: "complete", failed_eval_runs: 1 })).toBe(
      "Retry 1 evaluation"
    );
    expect(
      resumeLabel({
        run_state: "complete",
        failed_unit_runs: 2,
        failed_eval_runs: 1,
      })
    ).toBe("Retry 2 failed");
  });

  it("resumes a stopped run, even if only its evals were left", () => {
    expect(resumeLabel({ run_state: "stopped" })).toBe("Resume");
  });

  it("is hidden while running and after a crash", () => {
    for (const run_state of [
      "running",
      "stopping",
      "evaluating",
      "error",
    ] as const) {
      expect(resumeLabel({ run_state, failed_unit_runs: 1 })).toBeNull();
    }
  });

  it("is hidden when the server doesn't count failed runs yet", () => {
    expect(
      resumeLabel({ run_state: "complete", failed_unit_runs: undefined })
    ).toBeNull();
  });
});

describe("a completed run", () => {
  it("doesn't look successful when runs or evals failed", () => {
    expect(title({})).toBe("Bulk run complete");
    for (const failures of [{ failed_unit_runs: 4 }, { failed_eval_runs: 1 }]) {
      expect(title(failures)).toBe("Bulk run completed with errors");
    }
  });
});

function title(snapshot: Partial<BulkProgressSnapshot>) {
  return cardModel({ run_state: "complete", ...snapshot }).title;
}

function resumeLabel(snapshot: Partial<BulkProgressSnapshot>) {
  return cardModel(snapshot).resumeLabel;
}

function cardModel(snapshot: Partial<BulkProgressSnapshot>) {
  return buildCardModel(
    {
      completed_unit_runs: 3,
      failed_unit_runs: 0,
      total_unit_runs: 3,
      total_rows: 3,
      total_workflows: 1,
      current_row_number: 3,
      current_workflow_number: 1,
      workflow_title: "",
      ...snapshot,
    } as BulkProgressSnapshot,
    null
  );
}
