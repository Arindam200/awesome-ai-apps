/**
 * Small JSON-over-HTTP client for the GitHub and Discord APIs: per-request timeout, bounded retries on
 * 429 and 5xx (honouring Retry-After), and errors that never contain request headers or tokens.
 */

export interface RequestOptions {
  readonly method?: "GET" | "POST" | "PATCH";
  readonly headers?: Record<string, string>;
  readonly body?: unknown;
  readonly timeoutMs?: number;
  readonly maxRetries?: number;
  /** "text" returns the body as a string (e.g. a raw Markdown file) instead of parsing JSON. */
  readonly parse?: "json" | "text";
  /** Injected in tests. */
  readonly fetchImpl?: typeof fetch;
  readonly sleep?: (ms: number) => Promise<void>;
}

export interface JsonResponse<T> {
  readonly data: T;
  readonly headers: Headers;
}

export class HttpError extends Error {
  override readonly name = "HttpError";
  constructor(
    readonly status: number,
    readonly url: string,
    readonly bodySnippet: string,
  ) {
    super(`HTTP ${status} from ${url}${bodySnippet ? `: ${bodySnippet}` : ""}`);
  }
}

const DEFAULT_TIMEOUT_MS = 15_000;
const DEFAULT_MAX_RETRIES = 3;
const MAX_BACKOFF_MS = 30_000;
const SNIPPET_CHARS = 300;

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

function isRetryable(status: number): boolean {
  return status === 429 || status >= 500;
}

/** Retry-After in seconds or as an HTTP date; falls back to exponential backoff. */
export function retryDelayMs(headers: Headers, attempt: number): number {
  const header = headers.get("retry-after");
  if (header) {
    const seconds = Number(header);
    if (Number.isFinite(seconds) && seconds >= 0) {
      return Math.min(seconds * 1000, MAX_BACKOFF_MS);
    }
    const date = Date.parse(header);
    if (!Number.isNaN(date)) {
      return Math.min(Math.max(date - Date.now(), 0), MAX_BACKOFF_MS);
    }
  }
  return Math.min(500 * 2 ** attempt, MAX_BACKOFF_MS);
}

/**
 * Strips the query string so tokens passed as parameters can never reach logs, and hides the token
 * that a Discord webhook URL carries in its path (/api/webhooks/<id>/<token>).
 */
export function safeUrl(url: string): string {
  const parsed = new URL(url);
  return `${parsed.origin}${parsed.pathname.replace(/(\/webhooks\/\d+\/)[^/]+/, "$1[redacted]")}`;
}

export async function requestJson<T>(url: string, options: RequestOptions = {}): Promise<JsonResponse<T>> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const sleep = options.sleep ?? defaultSleep;
  const maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES;
  const headers: Record<string, string> = { accept: "application/json", ...options.headers };
  let body: string | undefined;
  if (options.body !== undefined) {
    headers["content-type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  for (let attempt = 0; ; attempt++) {
    let response: Response;
    try {
      response = await fetchImpl(url, {
        method: options.method ?? "GET",
        headers,
        body,
        signal: AbortSignal.timeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS),
      });
    } catch (error) {
      // Network failures and timeouts are retried like a 5xx.
      if (attempt >= maxRetries) {
        throw error;
      }
      await sleep(retryDelayMs(new Headers(), attempt));
      continue;
    }

    if (response.ok) {
      let text = "";
      try {
        text = response.status === 204 ? "" : await response.text();
      } catch (error) {
        // The connection dropped while the body was arriving: retried like any network failure
        // (never for a POST, which is sent with maxRetries: 0). Malformed JSON below isn't retried.
        if (attempt >= maxRetries) {
          throw error;
        }
        await sleep(retryDelayMs(new Headers(), attempt));
        continue;
      }
      const data = (response.status === 204 ? null : options.parse === "text" ? text : JSON.parse(text)) as T;
      return { data, headers: response.headers };
    }
    if (isRetryable(response.status) && attempt < maxRetries) {
      await response.body?.cancel();
      await sleep(retryDelayMs(response.headers, attempt));
      continue;
    }
    const text = await response.text().catch(() => "");
    throw new HttpError(response.status, safeUrl(url), text.slice(0, SNIPPET_CHARS));
  }
}
