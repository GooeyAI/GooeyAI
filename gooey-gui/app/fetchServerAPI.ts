export async function fetchServerAPI<T = unknown>(
  path: string,
  kwargs: Record<string, unknown> = {},
): Promise<T> {
  if (!path.startsWith("/__/")) {
    throw new Error(`fetchServerApi can only be used for internal API calls`);
  }
  let response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(kwargs),
  });
  if (!response.ok) {
    let text = await response.text();
    throw new ServerAPIError(path, response.status, text);
  }
  return response.json() as Promise<T>;
}

/** Keeps the old message; `detail` is the server's own reason, when it gave one. */
export class ServerAPIError extends Error {
  readonly status: number;
  readonly detail: string | null;

  constructor(path: string, status: number, text: string) {
    super(`fetchServerApi ${path} failed: ${status} ${text}`);
    this.status = status;
    this.detail = parseDetail(text);
  }
}

function parseDetail(text: string): string | null {
  try {
    const { detail } = JSON.parse(text);
    return typeof detail === "string" ? detail : null;
  } catch {
    return null;
  }
}
