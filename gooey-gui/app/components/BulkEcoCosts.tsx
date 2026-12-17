import { useEffect, useRef, useState } from "react";

import type { CustomComponentProps } from "~/components";
import { fetchServerAPI } from "~/fetchServerAPI";
import type { TreeNode } from "~/renderer";
import { RenderedChildren } from "~/renderer";

const LIVE_REFRESH_MS = 10_000;

/**
 * The eco cost section of a bulk run. The server works it out on each request, so it
 * always uses the latest estimates. It refreshes as runs finish, but not too often.
 */
export function BulkEcoCosts({
  url,
  run_id,
  uid,
  finished_runs,
  is_running,
  onChange,
  state,
}: CustomComponentProps & {
  url: string;
  run_id: string;
  uid: string;
  finished_runs: number;
  is_running: boolean;
}) {
  const [section, setSection] = useState<TreeNode[] | "loading" | "failed">(
    "loading"
  );
  const lastFetch = useRef({ id: 0, time: 0 });

  useEffect(() => {
    const wait = is_running
      ? lastFetch.current.time + LIVE_REFRESH_MS - Date.now()
      : 0;
    const timer = setTimeout(
      () => {
        const id = lastFetch.current.id + 1;
        lastFetch.current = { id, time: Date.now() };
        const isLatest = () => lastFetch.current.id === id;
        fetchServerAPI<{ children: TreeNode[] }>(url, { run_id, uid }).then(
          ({ children }) => isLatest() && setSection(children),
          () =>
            // keep showing the last estimates if only a refresh failed
            isLatest() &&
            setSection((prev) => (prev === "loading" ? "failed" : prev))
        );
      },
      Math.max(0, wait)
    );
    return () => clearTimeout(timer);
  }, [url, run_id, uid, finished_runs, is_running]);

  if (section === "loading") {
    return <p className="text-muted">🌱 Calculating eco cost...</p>;
  }
  if (section === "failed") {
    return <p className="text-muted">🌱 Couldn't load the eco cost.</p>;
  }
  return (
    <RenderedChildren children={section} onChange={onChange} state={state} />
  );
}
