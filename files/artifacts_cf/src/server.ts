/// Serves artifacts' files, each artifact on its own subdomain; see wrangler.jsonc.

type Env = {
  GOOEY_API_URL: string;
  ARTIFACTS_WORKER_SECRET: string;
};

// for pages that don't exist
const NEW_PAGE_URL = "https://gooey.ai/new";

/** Gooey's answer for a file (`artifact_file_route` in routers/artifacts.py). */
type ArtifactFile = {
  // links to its contents in Modal's storage, one per 8 MiB, in order
  download_urls: string[];
  // one person's preview, which only loads in Gooey's page
  is_preview: boolean;
  gooey_origin: string;
  app_url: string;
};

// Esc in the frame, for the Gooey page around it; not when the page used Esc itself
const ESCAPE_RELAY_SCRIPT =
  "<script>addEventListener('keydown',function(e){" +
  "if(e.key==='Escape'&&!e.defaultPrevented)parent.postMessage('gooey-artifact:escape','*')" +
  "})</script>";

const CONTENT_TYPES: Record<string, string> = {
  html: "text/html; charset=utf-8",
  htm: "text/html; charset=utf-8",
  css: "text/css; charset=utf-8",
  js: "text/javascript; charset=utf-8",
  mjs: "text/javascript; charset=utf-8",
  json: "application/json",
  map: "application/json",
  webmanifest: "application/manifest+json",
  txt: "text/plain; charset=utf-8",
  md: "text/plain; charset=utf-8",
  csv: "text/csv; charset=utf-8",
  xml: "application/xml",
  svg: "image/svg+xml",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  avif: "image/avif",
  ico: "image/x-icon",
  woff: "font/woff",
  woff2: "font/woff2",
  ttf: "font/ttf",
  otf: "font/otf",
  mp3: "audio/mpeg",
  wav: "audio/wav",
  ogg: "audio/ogg",
  mp4: "video/mp4",
  webm: "video/webm",
  pdf: "application/pdf",
  wasm: "application/wasm",
  glb: "model/gltf-binary",
};

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405 });
    }
    const url = new URL(request.url);
    const path = getFilePath(url.pathname);
    // the domain itself has no artifact
    if (!path || url.hostname === "gooey.art") return notFound(request);
    try {
      const file = await getFile(env, url.hostname.split(".")[0], path);
      if (!file) return notFound(request);
      return await serveFile(request, file, path, url);
    } catch (error) {
      console.error(error);
      return new Response("This page couldn't be loaded. Try again.", {
        status: 502,
      });
    }
  },
};

async function serveFile(
  request: Request,
  file: ArtifactFile,
  path: string,
  url: URL,
): Promise<Response> {
  const isDownload = url.searchParams.has("download");
  const destination = request.headers.get("sec-fetch-dest");
  // a preview's link is no use on its own: private artifacts are only seen on Gooey
  if (file.is_preview && destination === "document" && !isDownload) {
    return Response.redirect(file.app_url, 302);
  }

  const extension = path.split(".").pop()!.toLowerCase();
  const headers = new Headers({
    "content-type": CONTENT_TYPES[extension] ?? "application/octet-stream",
    "x-content-type-options": "nosniff",
    // the Files view of Gooey's page reads them; no other site may
    "access-control-allow-origin": file.gooey_origin,
    // Ask Gooey edits the files in place
    "cache-control": file.is_preview ? "private, no-store" : "no-cache",
    // a preview's address is what lets it load, so other sites mustn't be sent it
    "referrer-policy": file.is_preview ? "no-referrer" : "strict-origin",
  });
  if (file.is_preview) {
    headers.set(
      "content-security-policy",
      `frame-ancestors 'self' ${file.gooey_origin}`,
    );
  }
  if (isDownload) {
    const name = encodeURIComponent(path.split("/").pop()!);
    headers.set("content-disposition", `attachment; filename*=UTF-8''${name}`);
  }
  if (request.method === "HEAD") return new Response(null, { headers });
  const response = new Response(await download(file.download_urls), {
    headers,
  });
  if (destination !== "iframe" || !extension.startsWith("htm")) return response;
  return new HTMLRewriter()
    .onDocument({
      end: (end) => void end.append(ESCAPE_RELAY_SCRIPT, { html: true }),
    })
    .transform(response);
}

/** Null for a malformed address. Gooey checks that it stays in the artifact's folder. */
function getFilePath(pathname: string): string | null {
  try {
    const path = decodeURIComponent(pathname).slice(1);
    return !path || path.endsWith("/") ? path + "index.html" : path;
  } catch {
    return null;
  }
}

/** Null when there's no such file, or whoever the address is for may not view it. */
async function getFile(
  env: Env,
  label: string,
  path: string,
): Promise<ArtifactFile | null> {
  const query = new URLSearchParams({ path });
  const response = await fetch(
    `${env.GOOEY_API_URL}/__/artifact-file/${encodeURIComponent(label)}/?${query}`,
    { headers: { authorization: `Bearer ${env.ARTIFACTS_WORKER_SECRET}` } },
  );
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`Gooey artifact file: ${response.status}`);
  return response.json<ArtifactFile>();
}

async function download(urls: string[]): Promise<ReadableStream<Uint8Array>> {
  if (!urls.length) return new Blob([]).stream();
  // the first one now, so a failure is still an error response and not a cut-off file
  const first = await fetchBlock(urls[0]);
  if (urls.length === 1) return first;
  const { readable, writable } = new TransformStream<Uint8Array>();
  void joinBlocks(first, urls.slice(1), writable).catch(() => {});
  return readable;
}

async function joinBlocks(
  first: ReadableStream<Uint8Array>,
  urls: string[],
  writable: WritableStream<Uint8Array>,
) {
  try {
    await first.pipeTo(writable, { preventClose: true });
    for (const url of urls) {
      await (await fetchBlock(url)).pipeTo(writable, { preventClose: true });
    }
    await writable.close();
  } catch (error) {
    await writable.abort(error);
  }
}

async function fetchBlock(url: string): Promise<ReadableStream<Uint8Array>> {
  const response = await fetch(url);
  if (!response.ok || !response.body) {
    throw new Error(`Modal block download failed: ${response.status}`);
  }
  return response.body;
}

/** Someone opening a missing page goes to Gooey; a page's missing script or image is a 404. */
function notFound(request: Request): Response {
  if (isPageVisit(request)) return Response.redirect(NEW_PAGE_URL, 302);
  return new Response("Not found", { status: 404 });
}

/** Not for frames, as Gooey would open inside its own page. */
function isPageVisit(request: Request): boolean {
  const destination = request.headers.get("sec-fetch-dest");
  if (destination) return destination === "document";
  // older browsers, and crawlers
  return (request.headers.get("accept") ?? "").includes("text/html");
}
