import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { WebsiteFile, WebsitePageProps } from "@gooey-types/website_props";
import type { CustomComponentProps } from "~/components";

// Mobile is a phone-width frame, centred
const MOBILE_WIDTH = 390;

type View = "desktop" | "mobile" | "files";

const VIEWS: { key: View; label: string; icon: string }[] = [
  { key: "desktop", label: "Desktop", icon: "fa-regular fa-display" },
  { key: "mobile", label: "Mobile", icon: "fa-regular fa-mobile" },
  { key: "files", label: "Files", icon: "fa-regular fa-folder" },
];

/** A website's body: the page in a sandboxed frame at desktop or phone width, or its
 *  files, and a full screen view without the Gooey chrome (`?view=full` opens in it). */
export function WebsitePage({
  title,
  srcdoc,
  src,
  sandbox,
  allow,
  files,
  sandbox_path,
  empty_message,
}: CustomComponentProps & WebsitePageProps) {
  const [view, setView] = useState<View>("desktop");
  const [fullScreen, setFullScreen] = useState(false);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("view") === "full") {
      setFullScreen(true);
    }
  }, []);

  useEffect(() => {
    if (!fullScreen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setFullScreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullScreen]);

  const hasPage = Boolean(srcdoc || src);
  const frame = hasPage ? (
    <iframe
      // when set, the browser shows this instead of src, so the frame never hits an expired link
      srcDoc={srcdoc ?? undefined}
      src={srcdoc ? undefined : src ?? undefined}
      title={title}
      className="w-100 h-100 border-0 d-block"
      style={{ background: "#fff" }}
      sandbox={sandbox}
      allow={allow}
      allowFullScreen
    />
  ) : (
    <div className="d-flex align-items-center justify-content-center h-100 text-muted p-4 text-center">
      {empty_message}
    </div>
  );

  if (fullScreen) {
    // portalled: the workspace pane is transformed, which would pin a fixed child to the
    // pane instead of the window (full screen only turns on after mount, so body exists)
    return createPortal(
      <div className="position-fixed top-0 start-0 w-100 h-100 bg-white" style={{ zIndex: 1080 }}>
        {frame}
        <button
          type="button"
          className="btn btn-sm btn-light border shadow-sm position-absolute top-0 end-0 m-2"
          onClick={() => setFullScreen(false)}
          title="Exit full screen (Esc)"
        >
          <i className="fa-regular fa-compress me-1" />
          Exit full screen
        </button>
      </div>,
      document.body
    );
  }

  return (
    <div className="d-flex flex-column gap-2 h-100 px-2 px-lg-0" style={{ minHeight: 0 }}>
      <div className="d-flex align-items-center gap-2 flex-wrap">
        <div className="btn-group btn-group-sm" role="group" aria-label="View">
          {VIEWS.map(({ key, label, icon }) => (
            <button
              key={key}
              type="button"
              className={`btn ${view === key ? "btn-dark" : "btn-outline-secondary"}`}
              onClick={() => setView(key)}
            >
              <i className={`${icon} me-1`} />
              {label}
            </button>
          ))}
        </div>
        <div className="flex-grow-1" />
        {src && (
          // the frame can't use the camera or microphone; the page in its own tab can
          <a
            className="btn btn-sm btn-outline-secondary"
            href={src}
            target="_blank"
            rel="noopener noreferrer"
            title="Open the page on its own, where it can use the camera and microphone"
          >
            <i className="fa-regular fa-arrow-up-right-from-square me-1" />
            Open in new tab
          </a>
        )}
        {hasPage && (
          <button
            type="button"
            className="btn btn-sm btn-outline-secondary"
            onClick={() => setFullScreen(true)}
          >
            <i className="fa-regular fa-expand me-1" />
            Full screen
          </button>
        )}
      </div>
      <div className="flex-grow-1" style={{ minHeight: 0 }}>
        {view === "files" ? (
          <WebsiteFiles files={files} sandboxPath={sandbox_path} />
        ) : view === "mobile" ? (
          <div
            className="d-flex justify-content-center h-100 rounded py-3"
            style={{ background: "var(--bs-tertiary-bg, #f3f4f6)" }}
          >
            <div
              className="border rounded-4 overflow-hidden shadow-sm bg-white"
              style={{ width: MOBILE_WIDTH, maxWidth: "100%", height: "100%" }}
            >
              {frame}
            </div>
          </div>
        ) : (
          <div className="h-100 border rounded overflow-hidden">{frame}</div>
        )}
      </div>
    </div>
  );
}

function WebsiteFiles({
  files,
  sandboxPath,
}: {
  files: WebsiteFile[];
  sandboxPath?: string | null;
}) {
  const [path, setPath] = useState(files[0]?.path);
  const file = files.find((entry) => entry.path === path) ?? files[0];
  const lines = file?.content?.split("\n") ?? [];

  return (
    <div className="d-flex border rounded-3 bg-body overflow-hidden h-100" style={{ minHeight: 0 }}>
      <div
        className="border-end bg-body-tertiary p-2 overflow-auto flex-shrink-0"
        style={{ width: 220 }}
      >
        {sandboxPath && <CopyPath path={sandboxPath} />}
        {files.map((entry) => (
          <button
            key={entry.path}
            type="button"
            onClick={() => setPath(entry.path)}
            className={`btn btn-sm w-100 d-flex align-items-center gap-2 text-start rounded-2 border-0 ${
              entry.path === file?.path ? "bg-body-secondary" : ""
            }`}
          >
            <i className="fa-regular fa-file-lines" aria-hidden="true" />
            <span className="flex-grow-1 text-truncate">{entry.path}</span>
            <span className="text-muted small">{entry.size_label}</span>
          </button>
        ))}
      </div>
      <div className="d-flex flex-column flex-grow-1" style={{ minWidth: 0 }}>
        {file && (
          <div className="d-flex align-items-center gap-3 border-bottom px-3 py-2 small">
            <span className="fw-semibold flex-grow-1 text-truncate">{file.path}</span>
            <span className="text-muted">
              {file.type_label} · {file.size_label}
            </span>
            {file.download_url && (
              <a href={file.download_url} className="text-reset text-decoration-none">
                <i className="fa-regular fa-download me-1" />
                Download
              </a>
            )}
          </div>
        )}
        <div className="flex-grow-1 overflow-auto" style={{ minHeight: 0 }}>
          {file?.content != null ? (
            <table className="font-monospace small mb-0" style={{ borderSpacing: 0 }}>
              <tbody>
                {lines.map((line, i) => (
                  <tr key={i}>
                    <td
                      className="text-muted text-end user-select-none px-3"
                      style={{ verticalAlign: "top" }}
                    >
                      {i + 1}
                    </td>
                    <td className="pe-3" style={{ whiteSpace: "pre" }}>
                      {line}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="text-muted p-4">
              {file ? "This file can't be shown here; download it to look at it." : "No files yet."}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/** The folder as a function sees it, to paste into a function's `site_dir` variable. */
function CopyPath({ path }: { path: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () =>
    navigator.clipboard?.writeText(path).then(
      () => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      },
      () => {}
    );
  return (
    <button
      type="button"
      className="btn btn-sm w-100 text-start text-muted border-0 mb-1"
      onClick={copy}
      title="Copy this folder's path, for a function's site_dir variable"
    >
      <i className="fa-regular fa-copy me-1" />
      <span className="font-monospace small">{copied ? "Copied" : path}</span>
    </button>
  );
}
