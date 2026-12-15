import { cssBundleHref } from "@remix-run/css-bundle";
import type { LinksFunction, V2_MetaFunction } from "@remix-run/node";
import { BeyondAccuracyTalk } from "./BeyondAccuracyTalk";
import { talk } from "./talk-content";
import talkStyles from "./talk.css";

/**
 * /talks/beyond-accuracy - a conference talk run from the local dev server. A Remix route
 * of its own rather than a Python page: it must work with no network, and the app shell
 * (app.tsx) loads Bootstrap and Prism from CDNs and needs the backend.
 */
export default function BeyondAccuracyRoute() {
  return <BeyondAccuracyTalk />;
}

// root.tsx skips its Font Awesome CDN stylesheet; talk.css bundles the icons instead
export const handle = { offline: true };

export const links: LinksFunction = () => [
  // the design-system tokens and the model picker's own styles
  ...(cssBundleHref ? [{ rel: "stylesheet", href: cssBundleHref }] : []),
  { rel: "stylesheet", href: talkStyles },
];

export const meta: V2_MetaFunction = () => [{ title: talk.meta.title }];
