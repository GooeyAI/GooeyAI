import { useEffect } from "react";

/** Cmd+Enter / Ctrl+Enter presses the page's Run button, marked with `data-run-shortcut`.
 *
 *  Listens in the capture phase so it wins over CodeMirror, which binds the same keys to
 *  "insert blank line". A run in progress has no marked button, so the keys never stop it. */
export function useRunShortcut() {
  useEffect(() => {
    document.addEventListener("keydown", onKeyDown, true);
    return () => document.removeEventListener("keydown", onKeyDown, true);
  }, []);
}

function onKeyDown(event: KeyboardEvent) {
  if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey)) return;
  if (event.shiftKey || event.altKey || event.isComposing) return;
  // the chat widgets have their own message box, and an open dialog covers the Run button
  if (
    event.target instanceof Element &&
    event.target.closest("#gooey-embed, #gooey-builder-embed")
  ) {
    return;
  }
  if (document.querySelector('[role="dialog"]')) return;

  const runButton = document.querySelector<HTMLButtonElement>(
    "button[data-run-shortcut]"
  );
  if (!runButton) return;
  event.preventDefault();
  event.stopPropagation();
  // holding the keys down must not start a run per repeat
  if (event.repeat) return;
  runButton.click();
}
