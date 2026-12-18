import type { LinksFunction } from "@remix-run/node";
import { json } from "@remix-run/node"; // Depends on the runtime you choose
import type { ShouldRevalidateFunction } from "@remix-run/react";
import {
  isRouteErrorResponse,
  Links,
  LiveReload,
  Meta,
  Outlet,
  Scripts,
  ScrollRestoration,
  useLoaderData,
  useMatches,
  useRouteError,
} from "@remix-run/react";
import { captureRemixErrorBoundaryError } from "@sentry/remix";
import { globalProgressStyles, useGlobalProgress } from "~/global-progres-bar";
import {
  HydrationUtilsPostRender,
  HydrationUtilsPreRender,
} from "~/useHydrated";
import settings from "./settings";
import fontAwesomeFreeStyles from "~/styles/fontawesome-free.css";
import type { ReactNode } from "react";

export const links: LinksFunction = globalProgressStyles;

declare global {
  interface Window {
    ENV: typeof settings;
  }
}

// export env vars to the client
export async function loader() {
  return json({
    ENV: {
      SENTRY_DSN: settings.SENTRY_DSN,
      SENTRY_RELEASE: settings.SENTRY_RELEASE,
      SERVER_HOST: settings.SERVER_HOST,
      FONTAWESOME_KIT_URL: settings.FONTAWESOME_KIT_URL,
    },
  });
}

export const shouldRevalidate: ShouldRevalidateFunction = () => false;

export default function App() {
  const { ENV } = useLoaderData<typeof loader>();
  return (
    <Scaffold ENV={ENV}>
      <Outlet />
    </Scaffold>
  );
}

function Scaffold({
  children,
  ENV,
}: {
  children?: ReactNode;
  ENV?: Partial<typeof settings>;
}) {
  useGlobalProgress();
  const standalone = useMatches().some(({ handle }) => handle?.standalone);
  let faviconBase = "";
  let icons;
  let content = children;
  if (standalone) {
    faviconBase = "/talk-assets";
  } else {
    if (ENV?.FONTAWESOME_KIT_URL) {
      icons = <script src={ENV.FONTAWESOME_KIT_URL} crossOrigin="anonymous" />;
    } else {
      icons = <link rel="stylesheet" href={fontAwesomeFreeStyles} />;
    }
    if (ENV) {
      content = <AppSupport ENV={ENV}>{children}</AppSupport>;
    }
  }

  return (
    <html lang="en">
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width,initial-scale=1" />
        <Meta />
        <Links />
        <link
          rel="icon"
          href={`${faviconBase}/favicon.ico`}
          media="(prefers-color-scheme: light)"
        />
        <link
          rel="icon"
          href={`${faviconBase}/favicon-dark.ico`}
          media="(prefers-color-scheme: dark)"
        />
        {icons}
      </head>
      <body>
        {content}
        <Scripts />
        {!standalone && <LiveReload />}
      </body>
    </html>
  );
}

function AppSupport({
  children,
  ENV,
}: {
  children?: ReactNode;
  ENV: Partial<typeof settings>;
}) {
  return (
    <>
      <div
        id="portal"
        style={{ position: "fixed", left: 0, top: 0, zIndex: 9999 }}
      />
      <script
        // load client side env vars
        dangerouslySetInnerHTML={{
          __html: `window.ENV = ${JSON.stringify(ENV)};`,
        }}
      />
      <HydrationUtilsPreRender />
      {children}
      <HydrationUtilsPostRender />
      <ScrollRestoration />
    </>
  );
}

const reloadOnErrors = [
  "TypeError: Failed to fetch",
  "TypeError: Load failed",
  "Network Error",
  "NetworkError",
];

export function ErrorBoundary() {
  const error = useRouteError();

  if (
    reloadOnErrors.some((msg) =>
      `${error}`.toLowerCase().includes(msg.toLowerCase())
    )
  ) {
    window.location.reload();
  }

  captureRemixErrorBoundaryError(error);
  console.error(error);

  // when true, this is what used to go to `CatchBoundary`
  if (isRouteErrorResponse(error)) {
    return (
      <Scaffold>
        <p>Status: {error.status}</p>
        <pre>{JSON.stringify(error.data)}</pre>
      </Scaffold>
    );
  }

  return (
    <Scaffold>
      <h1>Uh oh ...</h1>
      <p>Something went wrong.</p>
      <pre>{`${error}`}</pre>
    </Scaffold>
  );
}
