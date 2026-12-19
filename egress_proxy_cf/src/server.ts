//
// Fetches a user-provided url for gooey-server, so that the request leaves from
// Cloudflare's network instead of ours. A url that points at our private
// network (or redirects or resolves to it) then reaches nothing of ours.
//
// The caller (daras_ai_v2/safe_requests.py) POSTs the request it wants made as
// json: {method, url, headers}. Only that is sent to the target - nothing from
// the POST itself (e.g. the Cloudflare Access token) is passed on.
//
// To deploy, see wrangler.jsonc in this directory.
//

// Set when this worker failed the request itself.
const ERROR_HEADER = "x-gooey-egress-error";
// The target's Content-Length. Ours describes this response's own body, which
// is empty for a HEAD however large the file is.
const CONTENT_LENGTH_HEADER = "x-gooey-content-length";
// Set on every response from this worker, so the caller can tell it apart
// from e.g. a Cloudflare Access login page.
const PROXY_HEADER = "x-gooey-egress-proxy";
// The url that was finally fetched, after redirects.
const FINAL_URL_HEADER = "x-gooey-final-url";

// The callers only download, so nothing else is forwarded.
const ALLOWED_METHODS = ["GET", "HEAD"];

interface TargetRequest {
  method: string;
  url: string;
  headers?: Record<string, string>;
}

export default {
  async fetch(request) {
    let upstream: Response;
    try {
      let { method, url, headers } = await request.json<TargetRequest>();
      if (!ALLOWED_METHODS.includes(method)) {
        throw new Error(`method not allowed: ${method}`);
      }
      let { protocol } = new URL(url);
      if (protocol !== "http:" && protocol !== "https:") {
        throw new Error(`scheme not allowed: ${protocol}`);
      }
      upstream = await fetch(url, { method, headers });
    } catch (e) {
      return errorResponse(String(e));
    }
    let response = new Response(upstream.body, upstream);
    response.headers.delete(ERROR_HEADER);
    response.headers.delete(CONTENT_LENGTH_HEADER);
    response.headers.set(PROXY_HEADER, "1");
    response.headers.set(FINAL_URL_HEADER, upstream.url);
    let contentLength = upstream.headers.get("content-length");
    if (contentLength) {
      response.headers.set(CONTENT_LENGTH_HEADER, contentLength);
    }
    return response;
  },
} satisfies ExportedHandler;

function errorResponse(message: string): Response {
  return new Response(message, {
    status: 502,
    headers: { [PROXY_HEADER]: "1", [ERROR_HEADER]: message },
  });
}
