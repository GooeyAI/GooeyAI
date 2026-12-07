import { useEffect, useState } from "react";

/** A control a page hands the top bar (with `page_controls` set): a tab, drawn where the
 *  view tabs go, or an action, drawn as an icon button left of Publish. Below lg the bar
 *  lists both in its menu sheet instead. The page keeps their state; the bar only draws. */
export type PageControl = {
  key: string;
  kind: "tab" | "action";
  label: string;
  iconClass: string;
  active?: boolean;
  /** Opens in a new tab. */
  href?: string;
  onPick?: () => void;
  /** Shown greyed out in the bar, and left out of the sheet. */
  disabled?: boolean;
};

const NO_CONTROLS: PageControl[] = [];
let current = NO_CONTROLS;
const listeners = new Set<() => void>();

/** For the page: hand these to the bar, and take them back when the page goes. */
export function useProvidePageControls(controls: PageControl[]) {
  useEffect(() => setPageControls(controls));
  useEffect(() => () => setPageControls(NO_CONTROLS), []);
}

/** For the bar: what the page on screen handed it. */
export function usePageControls(): PageControl[] {
  const [controls, setControls] = useState(current);
  useEffect(() => {
    setControls(current);
    return subscribe(() => setControls(current));
  }, []);
  return controls;
}

function setPageControls(controls: PageControl[]) {
  current = controls;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
