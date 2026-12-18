import type { LinksFunction } from "@remix-run/node";
import type { V2_MetaFunction } from "@remix-run/react";
import { BeyondAccuracyTalk } from "~/components/BeyondAccuracyTalk";
import { talkChrome } from "~/components/BeyondAccuracyTalk/article-content";
import talkStyles from "~/components/BeyondAccuracyTalk/talk.css";
import ecoModalStyles from "~/components/EcoModal.css";
import appStyles from "~/styles/app.css";

export const handle = { standalone: true };

export const meta: V2_MetaFunction = () => [{ title: talkChrome.presentation }];

export const links: LinksFunction = () => [
  { rel: "stylesheet", href: "/talk-assets/vendor/bootstrap-5.2.3.min.css" },
  {
    rel: "stylesheet",
    href: "/talk-assets/vendor/fontawesome/css/all.min.css",
  },
  { rel: "stylesheet", href: appStyles },
  { rel: "stylesheet", href: ecoModalStyles },
  { rel: "stylesheet", href: talkStyles },
];

export default function BeyondAccuracyRoute() {
  return <BeyondAccuracyTalk />;
}
