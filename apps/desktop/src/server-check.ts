import { looksLikeBotdeskPage } from "./rules";

export type CheckResult = { ok: true } | { ok: false; error: string };
type Fetch = (url: string, init?: RequestInit) => Promise<Response>;

const HEALTH_TIMEOUT_MS = 8_000;
const PAGE_TIMEOUT_MS = 12_000;

/**
 * Does `origin` really serve BotDesk? First the API's health check (`/api/v1/health`, served on
 * the same address when the API sits behind the web app, as on Vercel); if that isn't there, the
 * home page, which must be the BotDesk web app. An address that redirects to another site fails:
 * the window would only show `origin`, and send the rest to the browser. Never throws.
 */
export async function checkServer(origin: string, fetchFn: Fetch): Promise<CheckResult> {
  if (await healthy(origin, fetchFn)) return { ok: true };
  try {
    const res = await fetchFn(`${origin}/`, { signal: AbortSignal.timeout(PAGE_TIMEOUT_MS), redirect: "follow" });
    const landed = leftOrigin(res, origin);
    if (landed) return { ok: false, error: `That address sends you on to ${landed}. Enter that address instead.` };
    if (!res.ok) return { ok: false, error: `The server answered with an error (${res.status}). Check the address.` };
    if (looksLikeBotdeskPage(await res.text())) return { ok: true };
    return { ok: false, error: "That address works, but it isn't a BotDesk server." };
  } catch (error) {
    return { ok: false, error: unreachable(error) };
  }
}

async function healthy(origin: string, fetchFn: Fetch): Promise<boolean> {
  try {
    const res = await fetchFn(`${origin}/api/v1/health`, { signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS), headers: { accept: "application/json" } });
    if (leftOrigin(res, origin) || res.status !== 200 || !(res.headers.get("content-type") ?? "").includes("json")) return false;
    const body = (await res.json()) as { status?: unknown };
    return body.status === "ok";
  } catch {
    return false;
  }
}

/** The origin a followed redirect ended on, if it isn't `origin`. (A hand-made Response has no url.) */
function leftOrigin(res: Response, origin: string): string | null {
  if (!res.url) return null;
  const landed = new URL(res.url).origin;
  return landed === origin ? null : landed;
}

function unreachable(error: unknown): string {
  const name = error instanceof Error ? error.name : "";
  if (name === "TimeoutError" || name === "AbortError") return "The server didn't answer in time. Check the address and your connection.";
  return "Couldn't reach that address. Check it and your connection.";
}
