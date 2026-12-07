import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import type { WebsiteFile, WebsitePageProps } from "@gooey-types/website_props";
import type { CustomComponentProps } from "~/components";

// Mobile is a phone-width frame, centred
const MOBILE_WIDTH = 390;
// how long the full screen exit button stays before fading out
const EXIT_BUTTON_MS = 2500;

type View = "desktop" | "mobile" | "files";
// native: the browser's own full screen, asked for by a click; overlay: `?view=full` on load
type FullScreen = "native" | "overlay" | null;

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
  const [fullScreen, setFullScreen] = useState<FullScreen>(null);
  const exitFullScreen = useCallback(() => setFullScreen(null), []);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("view") === "full") {
      setFullScreen("overlay");
    }
  }, []);

  const hasPage = Boolean(srcdoc || src);
  const frame = hasPage ? (
    <iframe
      // when set, the browser shows this instead of src, so the frame never hits an expired link
      srcDoc={srcdoc ?? undefined}
      src={srcdoc ? undefined : (src ?? undefined)}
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
    return (
      <WebsiteFullScreen
        frame={frame}
        native={fullScreen === "native"}
        onExit={exitFullScreen}
      />
    );
  }

  return (
    // one card: the toolbar is its header row, so it reads as the page's own bar even
    // before there's a page to show
    <div className="h-100 px-2 px-lg-0" style={{ minHeight: 0 }}>
      <div className="d-flex flex-column h-100 border rounded-3 overflow-hidden bg-body">
        <div className="d-flex align-items-center gap-2 flex-wrap px-2 py-2 border-bottom">
          <div
            className="btn-group btn-group-sm"
            role="group"
            aria-label="View"
          >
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
          {src ? (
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
          ) : (
            <button
              type="button"
              className="btn btn-sm btn-outline-secondary"
              disabled
            >
              <i className="fa-regular fa-arrow-up-right-from-square me-1" />
              Open in new tab
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm btn-outline-secondary"
            disabled={!hasPage}
            onClick={() => setFullScreen("native")}
          >
            <i className="fa-regular fa-expand me-1" />
            Full screen
          </button>
        </div>
        <div className="flex-grow-1" style={{ minHeight: 0 }}>
          {view === "files" ? (
            <WebsiteFiles files={files} sandboxPath={sandbox_path} />
          ) : view === "mobile" ? (
            <div
              className="d-flex justify-content-center h-100 py-3"
              style={{ background: "var(--bs-tertiary-bg, #f3f4f6)" }}
            >
              <div
                className="border rounded-4 overflow-hidden shadow-sm bg-white"
                style={{
                  width: MOBILE_WIDTH,
                  maxWidth: "100%",
                  height: "100%",
                }}
              >
                {frame}
              </div>
            </div>
          ) : (
            frame
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * The page over the whole window. With `native`, the browser's own full screen, which
 * also hides the browser's chrome and exits on Esc even while the page has focus (key
 * presses inside the frame never reach this window). The exit button fades out and comes
 * back when the mouse reaches the top right corner.
 */
function WebsiteFullScreen({
  frame,
  native,
  onExit,
}: {
  frame: ReactNode;
  native: boolean;
  onExit: () => void;
}) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const hideTimer = useRef<ReturnType<typeof setTimeout>>();
  const [showExit, setShowExit] = useState(true);

  const exit = useCallback(() => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    onExit();
  }, [onExit]);

  const revealExit = useCallback(() => {
    setShowExit(true);
    clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => setShowExit(false), EXIT_BUTTON_MS);
  }, []);

  useEffect(() => {
    revealExit();
    return () => clearTimeout(hideTimer.current);
  }, [revealExit]);

  useEffect(() => {
    const overlay = overlayRef.current;
    if (!native || !overlay?.requestFullscreen) return;
    overlay.requestFullscreen().catch(() => {});
    // the browser's Esc (or its own exit) leaves full screen without telling us otherwise
    const onChange = () => {
      if (!document.fullscreenElement) onExit();
    };
    document.addEventListener("fullscreenchange", onChange);
    return () => {
      document.removeEventListener("fullscreenchange", onChange);
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    };
  }, [native, onExit]);

  useEffect(() => {
    // without the browser's full screen, Esc only reaches us while this window has focus
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") exit();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [exit]);

  // portalled: the workspace pane is transformed, which would pin a fixed child to the
  // pane instead of the window (full screen only turns on after mount, so body exists)
  return createPortal(
    <div
      ref={overlayRef}
      className="position-fixed top-0 start-0 w-100 h-100 bg-white"
      style={{ zIndex: 1080 }}
    >
      {frame}
      {/* the mouse over the frame is the page's, not ours: this corner is where we see it */}
      <div
        className="position-absolute top-0 end-0 d-flex justify-content-end align-items-start p-2"
        style={{ width: 220, height: 72 }}
        onMouseEnter={revealExit}
        onMouseMove={revealExit}
      >
        <button
          type="button"
          className="btn btn-sm btn-light border shadow-sm"
          style={{
            opacity: showExit ? 1 : 0,
            transition: "opacity 300ms ease",
            pointerEvents: showExit ? "auto" : "none",
          }}
          onClick={exit}
          onFocus={revealExit}
          title="Exit full screen (Esc)"
        >
          <i className="fa-regular fa-compress me-1" />
          Exit full screen
        </button>
      </div>
    </div>,
    document.body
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
    <div
      className="d-flex bg-body overflow-hidden h-100"
      style={{ minHeight: 0 }}
    >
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
            <span className="fw-semibold flex-grow-1 text-truncate">
              {file.path}
            </span>
            <span className="text-muted">
              {file.type_label} · {file.size_label}
            </span>
            {file.download_url && (
              <a
                href={file.download_url}
                className="text-reset text-decoration-none"
              >
                <i className="fa-regular fa-download me-1" />
                Download
              </a>
            )}
          </div>
        )}
        <div className="flex-grow-1 overflow-auto" style={{ minHeight: 0 }}>
          {file?.content != null ? (
            <table
              className="font-monospace small mb-0"
              style={{ borderSpacing: 0 }}
            >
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
              {file
                ? "This file can't be shown here; download it to look at it."
                : "No files yet."}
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
