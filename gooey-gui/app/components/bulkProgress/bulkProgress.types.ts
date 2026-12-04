export type {
  BulkProgressCardProps,
  BulkProgressSnapshot,
  BulkRunnerRunState,
} from "@gooey-types/bulk_progress_props";

export type WorkflowDisplay = {
  prefix: string;
  title: string;
  url: string;
  failedAt: number | null;
  elapsedSeconds: number | null;
};

export type DetailDisplay = {
  rowLabel: string;
  showStoppingMessage: boolean;
  workflow: WorkflowDisplay | null;
  inputPrompt?: string | null;
  inputAudioUrl?: string | null;
  lastCompleted?: {
    title: string;
    url: string;
    credits?: number | null;
    runTimeSeconds?: number | null;
  };
};

export type RetryAction = {
  count: number;
  label: string;
  icon: string;
};

export type CompleteCardModel = {
  kind: "complete";
  title: string;
  totalRuns: number;
  failedRuns: number;
  totalRows: number;
  rowsCaption: string;
  totalTime: string;
  averageRunTime: string;
  credits: string;
  averageCredits: string;
  showRerun: boolean;
  retry: RetryAction | null;
};

export type ActiveCardModel = {
  kind: "active";
  cardClass: string;
  title: string;
  headline: string;
  metaParts: string[];
  marker: "dot" | "stop" | null;
  ringPercent: number;
  ringLabel: string;
  detail: DetailDisplay | null;
  showRerun: boolean;
  retry: RetryAction | null;
};

export type CardModel = CompleteCardModel | ActiveCardModel;
