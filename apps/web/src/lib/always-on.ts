/**
 * The one line a person runs on a computer that's always on, to link it (ADR 0052). It gets the
 * `botdesk` command from this BotDesk's own address, which sends it on to the newest release.
 */
import { COMMAND_ARCHIVE } from "./desktop-release";

/** The public BotDesk, which the command links to by itself (apps/desktop/src/rules.ts, PUBLIC_SERVER). */
export const PUBLIC_SERVER = "https://botdesk-team.vercel.app";

/**
 * `--allow-remote=all`: npm 12 and newer run a program from an address only when told to; older ones
 * ignore it. `--start` keeps it working from then on.
 */
export function linkCommand({ code, web, api }: { code: string; web: string; api: string }): string {
  const server = api === PUBLIC_SERVER ? "" : ` --server ${api}`;
  return `npx -y --allow-remote=all ${web}/downloads/${COMMAND_ARCHIVE} link ${code} --start${server}`;
}

/** Whether another computer can link to a BotDesk at this address: "yes", or what's in the way. */
export function reachableFrom(api: string): "anywhere" | "here-only" | "needs-https" {
  const { protocol, hostname } = new URL(api);
  if (hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]") return "here-only";
  return protocol === "https:" ? "anywhere" : "needs-https";
}

/** How many minutes a code still works, at least 1; null once it doesn't. */
export function minutesLeft(expiresAt: string, now: number): number | null {
  const left = Date.parse(expiresAt) - now;
  return left > 0 ? Math.max(1, Math.floor(left / 60_000)) : null;
}
