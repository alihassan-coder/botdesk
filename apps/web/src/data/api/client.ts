/**
 * The one way the web app talks to apps/api. Sends the session cookie with every
 * request and turns the API's error answers into an `ApiError` whose message can be
 * shown to people as is.
 */

/** Where the API lives, e.g. http://localhost:8000. Empty means "no API: use the mock". */
export function apiBaseUrl(): string {
  // Written out in full so Next can inline it into the browser bundle at build time.
  return (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
}

export class ApiError extends Error {
  /** HTTP status; 0 when the API couldn't be reached at all. */
  readonly status: number;
  /** Which error it is, when the API says (`{detail, code}`): for errors the app acts on, not only shows. */
  readonly code?: string;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

const UNREACHABLE = "Can't reach botdesk right now. Check your connection and try again.";
const SERVER_TROUBLE = "Something went wrong on our side. Try again in a moment.";
// A host in front of the API (Vercel takes 4.5 MB) can refuse a big upload without saying why.
const TOO_BIG = "That's too big for this server to take. Try a smaller file.";

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Sent as JSON; a FormData (file uploads) goes as multipart, with the boundary the browser sets. */
  body?: unknown;
  /** Still sent when the page closes meanwhile. */
  keepalive?: boolean;
}

function requestBody(body: unknown): RequestInit {
  if (body === undefined) return {};
  if (body instanceof FormData) return { body };
  return { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export async function apiFetch<T>(path: string, { method = "GET", body, keepalive }: RequestOptions = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, { method, credentials: "include", ...(keepalive ? { keepalive } : {}), ...requestBody(body) });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }

  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => undefined);
  if (!response.ok) {
    const tooBig = response.status === 413 && data === undefined;
    throw new ApiError(response.status, tooBig ? TOO_BIG : errorMessage(data), errorCode(data));
  }
  return data as T;
}

/** A picture or other bytes (a cloud computer's screen), with the same errors as `apiFetch`. `signal` cancels it. */
export async function apiFetchBlob(path: string, signal?: AbortSignal): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, { credentials: "include", signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(0, UNREACHABLE);
  }
  if (!response.ok) throw new ApiError(response.status, errorMessage(await response.json().catch(() => undefined)));
  return response.blob();
}

function errorCode(data: unknown): string | undefined {
  const code = (data as { code?: unknown } | undefined)?.code;
  return typeof code === "string" ? code : undefined;
}

/** FastAPI answers `{detail: "message"}`, or `{detail: [...]}` for invalid input (422). */
function errorMessage(data: unknown): string {
  const detail = (data as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) return detail.map(describeProblem).join(" ");
  return SERVER_TROUBLE;
}

interface ValidationProblem {
  loc?: (string | number)[];
  msg?: string;
}

/** {loc: ["body", "password"], msg: "String should …"} → "Password: String should …." */
function describeProblem({ loc = [], msg = "Invalid value" }: ValidationProblem): string {
  const field = String(loc.at(-1) ?? "");
  const label = field && field !== "body" ? `${field.charAt(0).toUpperCase()}${field.slice(1)}: ` : "";
  return `${label}${msg.replace(/\.$/, "")}.`;
}
