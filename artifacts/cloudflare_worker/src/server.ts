/// Serves artifacts' files, each artifact on its own subdomain; see wrangler.jsonc.
/// artifacts/links.py explains the addresses, and how someone logs in to a private one.

import { parseCookie, stringifySetCookie, type SetCookie } from "cookie";
import * as oauth from "oauth4webapi";
import mime from "mime";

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
    // private, and asked for with a valid access token
    is_private: boolean;
};

/** Gooey's 404: no such file, or whoever is asking may not view it. */
type MissingFile = {
    // only for a private artifact, without a valid access token
    authorize_url?: string;
};

// this folder is the Worker's; an artifact's own files in it aren't served
const RESERVED_FOLDER = "__gooey/";
const CALLBACK_PATH = "__gooey/callback";
const LOGIN_FAILED_PATH = "__gooey/login-failed";

// browsers only take a `__Host-` cookie from the host it's for, so other artifacts can't set it
const ACCESS_TOKEN_COOKIE = "__Host-gooey-access-token";
const ACCESS_TOKEN_MAX_AGE = 12 * 60 * 60;
// Gooey logs people in, with OAuth: see artifacts/links.py
const OAUTH_CLIENT: oauth.Client = {client_id: "gooey-artifacts"};
// one per login, named after its `state`, so that two tabs can log in at once
const LOGIN_COOKIE = "__Host-gooey-login-";
const LOGIN_MAX_AGE = 15 * 60;

export default {
    async fetch(request: Request, env: Env): Promise<Response> {
        if (request.method !== "GET" && request.method !== "HEAD") {
            return new Response("Method not allowed", {status: 405});
        }
        // no service workers, for public artifacts too: one would outlive the artifact being
        // made private, and see later visits and authorization codes
        if (request.headers.get("service-worker") === "script") {
            return new Response("Not found", {status: 404});
        }
        const url = new URL(request.url);
        const path = getFilePath(url.pathname);
        // the domain itself has no artifact
        if (!path || url.hostname === "gooey.art") return notFound(request);
        const label = url.hostname.split(".")[0];
        try {
            if (path.startsWith(RESERVED_FOLDER)) {
                return await serveReserved(request, env, path, url);
            }
            const file = await getFile(env, label, path, getAccessToken(request));
            if ("download_urls" in file) {
                return await serveFile(request, file, path);
            }
            if (file.authorize_url) return await authorize(request, file.authorize_url, url);
            return notFound(request);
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
): Promise<Response> {
    const headers = new Headers({
        "content-type": getContentType(path),
        "x-content-type-options": "nosniff",
        // private files are never stored; public ones are rechecked each time, as Ask Gooey
        // edits files in place
        "cache-control": file.is_private ? "private, no-store" : "no-cache",
        "referrer-policy": file.is_private ? "no-referrer" : "strict-origin",
    });
    if (file.is_private) {
        // no other site may frame, embed or read it, other artifacts included
        headers.set("content-security-policy", "frame-ancestors 'self'");
        headers.set("cross-origin-resource-policy", "same-origin");
    }
    if (request.method === "HEAD") return new Response(null, {headers});
    return new Response(await download(file.download_urls), {headers});
}

/** Sends someone opening a private artifact to Gooey, which sends them back to the callback. */
async function authorize(
    request: Request,
    authorizeUrl: string,
    url: URL,
): Promise<Response> {
    if (!isPageVisit(request)) return new Response("Not found", {status: 404});
    // without this header, `getAccessToken` would ignore the access token they came back with
    if (!request.headers.has("sec-fetch-dest")) {
        return plainPage(
            "This page is private. Open it over https, in an up-to-date browser.",
        );
    }
    const state = oauth.generateRandomState();
    const verifier = oauth.generateRandomCodeVerifier();
    const page = url.pathname + url.search;
    const target = new URL(authorizeUrl);
    const params = {
        response_type: "code",
        client_id: OAUTH_CLIENT.client_id,
        redirect_uri: `${url.origin}/${CALLBACK_PATH}`,
        state,
        code_challenge: await oauth.calculatePKCECodeChallenge(verifier),
        code_challenge_method: "S256",
    };
    for (const [name, value] of Object.entries(params)) {
        target.searchParams.set(name, value);
    }
    return redirect(target.href, [
        // cookies over 4 KB are dropped
        {
            name: LOGIN_COOKIE + state,
            value: `${verifier}.${page.length > 1000 ? "/" : page}`,
            maxAge: LOGIN_MAX_AGE,
        },
    ]);
}

async function serveReserved(
    request: Request,
    env: Env,
    path: string,
    url: URL,
): Promise<Response> {
    if (!isPageVisit(request)) return new Response("Not found", {status: 404});
    if (path === CALLBACK_PATH) {
        return await handleCallback(request, env, url);
    }
    if (path === LOGIN_FAILED_PATH) {
        return plainPage(
            "Logging in didn't work. Allow cookies for this site, then open the link again.",
        );
    }
    return notFound(request);
}

/** Always redirects, so that a page never has the code in its address. */
async function handleCallback(
    request: Request,
    env: Env,
    url: URL,
): Promise<Response> {
    const state = url.searchParams.get("state") ?? "";
    const failedUrl = `${url.origin}/${LOGIN_FAILED_PATH}`;
    // without the cookie, this browser didn't ask for this login
    const cookie = getCookie(request, LOGIN_COOKIE + state) ?? "";
    const [verifier, ...page] = cookie.split(".");
    if (!verifier) return redirect(failedUrl);
    const usedCookie = {name: LOGIN_COOKIE + state, value: "", maxAge: 0};
    const accessToken = await exchangeCode(env, url, state, verifier);
    if (!accessToken) return redirect(failedUrl, [usedCookie]);
    return redirect(getPageUrl(url.origin, page.join(".")), [
        usedCookie,
        {name: ACCESS_TOKEN_COOKIE, value: accessToken, maxAge: ACCESS_TOKEN_MAX_AGE},
    ]);
}

/** The page first asked for. An artifact's own scripts can set the cookie it comes from. */
function getPageUrl(origin: string, page: string): string {
    try {
        const url = new URL(origin + page);
        if (
            url.origin === origin &&
            !getFilePath(url.pathname)?.startsWith(RESERVED_FOLDER)
        ) {
            return url.href;
        }
    } catch {
    }
    return `${origin}/`;
}

/** Null when the code was used, is too old, or was for another address or browser. */
async function exchangeCode(
    env: Env,
    callbackUrl: URL,
    state: string,
    verifier: string,
): Promise<string | null> {
    const server: oauth.AuthorizationServer = {
        issuer: env.GOOEY_API_URL,
        token_endpoint: `${env.GOOEY_API_URL}/__/artifacts/token/`,
    };
    try {
        const response = await oauth.authorizationCodeGrantRequest(
            server,
            OAUTH_CLIENT,
            oauth.ClientSecretPost(env.ARTIFACTS_WORKER_SECRET),
            oauth.validateAuthResponse(server, OAUTH_CLIENT, callbackUrl, state),
            `${callbackUrl.origin}/${CALLBACK_PATH}`,
            verifier,
            // Gooey runs without https locally
            {[oauth.allowInsecureRequests]: env.GOOEY_API_URL.startsWith("http:")},
        );
        const token = await oauth.processAuthorizationCodeResponse(
            server,
            OAUTH_CLIENT,
            response,
        );
        return token.access_token;
    } catch (error) {
        console.error("Login failed:", error instanceof Error ? error.message : "");
        return null;
    }
}

/** Other artifacts are the same site as this one, so their requests carry its cookies too:
 *  the access token only counts for someone opening a page, and for that page's own requests. */
function getAccessToken(request: Request): string | null {
    const isOwn =
        request.headers.get("sec-fetch-dest") === "document" ||
        request.headers.get("sec-fetch-site") === "same-origin";
    return isOwn ? getCookie(request, ACCESS_TOKEN_COOKIE) : null;
}

function getCookie(request: Request, name: string): string | null {
    return parseCookie(request.headers.get("cookie") ?? "")[name] ?? null;
}

function redirect(location: string, cookies: SetCookie[] = []): Response {
    const headers = new Headers({location, "cache-control": "no-store"});
    for (const cookie of cookies) {
        headers.append(
            "set-cookie",
            stringifySetCookie({
                path: "/",
                secure: true,
                httpOnly: true,
                sameSite: "lax",
                ...cookie,
            }),
        );
    }
    return new Response(null, {status: 302, headers});
}

function plainPage(text: string): Response {
    return new Response(text, {
        status: 403,
        headers: {"cache-control": "no-store"},
    });
}

function getContentType(path: string): string {
    const type = mime.getType(path) ?? "application/octet-stream";
    // some browsers download text/markdown instead of showing it
    if (type === "text/markdown") return "text/plain; charset=utf-8";
    return type.startsWith("text/") ? `${type}; charset=utf-8` : type;
}

/** Null for a malformed address, or one with an encoded `..`: it goes in the address of our
 *  request to Gooey, which would then be to another of its routes, with our secret. */
function getFilePath(pathname: string): string | null {
    try {
        const path = decodeURIComponent(pathname).slice(1);
        if (path.split("/").some((part) => part === "." || part === "..")) return null;
        return !path || path.endsWith("/") ? path + "index.html" : path;
    } catch {
        return null;
    }
}

async function getFile(
    env: Env,
    label: string,
    path: string,
    accessToken: string | null,
): Promise<ArtifactFile | MissingFile> {
    const filePath = path.split("/").map(encodeURIComponent).join("/");
    const headers = new Headers({
        "x-artifacts-worker-secret": env.ARTIFACTS_WORKER_SECRET,
    });
    if (accessToken) headers.set("authorization", `Bearer ${accessToken}`);
    const response = await fetch(
        `${env.GOOEY_API_URL}/__/artifacts/${encodeURIComponent(label)}/${filePath}`,
        {headers},
    );
    if (response.status === 404) {
        // a proxy's own 404 isn't JSON
        return response.json<MissingFile>().catch(() => ({}));
    }
    if (!response.ok) throw new Error(`Gooey artifact file: ${response.status}`);
    return response.json<ArtifactFile>();
}

async function download(urls: string[]): Promise<ReadableStream<Uint8Array>> {
    if (!urls.length) return new Blob([]).stream();
    // the first one now, so a failure is still an error response and not a cut-off file
    const first = await fetchBlock(urls[0]);
    if (urls.length === 1) return first;
    const {readable, writable} = new TransformStream<Uint8Array>();
    void joinBlocks(first, urls.slice(1), writable).catch(() => {
    });
    return readable;
}

async function joinBlocks(
    first: ReadableStream<Uint8Array>,
    urls: string[],
    writable: WritableStream<Uint8Array>,
) {
    try {
        await first.pipeTo(writable, {preventClose: true});
        for (const url of urls) {
            await (await fetchBlock(url)).pipeTo(writable, {preventClose: true});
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
    return new Response("Not found", {status: 404});
}

/** Not for a page's own frames: Gooey would open inside them. */
function isPageVisit(request: Request): boolean {
    const destination = request.headers.get("sec-fetch-dest");
    if (destination) return destination === "document";
    // older browsers, and crawlers
    return (request.headers.get("accept") ?? "").includes("text/html");
}
