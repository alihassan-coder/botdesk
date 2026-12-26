import { createHmac, timingSafeEqual } from "node:crypto";

/*
 * Slack's calls for a server that sleeps (ADR 0063). A server that is always on holds a line to Slack open; one that
 * sleeps can't, so Slack calls this app, which is awake within a second. It opens no database and can't tell who wrote:
 * it only checks that the address is one of ours, keeps the call exactly as it came, and says "got it" within Slack's
 * three seconds. The queue wakes the server, and there the signature is checked (`channels/slack/mailbox.py`).
 *
 * No route uses it yet: it waits for the queue of the sleeping server (ADR 0061).
 */

const PURPOSE = "botdesk:slack-mailbox:v1";
const MOST = 1024 * 1024; // bytes

/** What lies in the queue. The body is base64, so not one byte changes: the signature covers all of them. */
export interface SlackLetter {
  address: string;
  body: string;
  signature: string;
  signedAt: string;
  /** Seconds. Slack's signature has to be fresh when the call arrives, not when somebody reads it. */
  arrivedAt: number;
}

interface Mailbox {
  /** SECRET_KEY, and the ones before it (SECRET_KEY_OLD). */
  secrets: string[];
  put: (letter: SlackLetter) => Promise<unknown>;
}

/** The last part of the address in an organization's Slack app: who it is, and that we made it. */
export function mailboxAddress(secret: string, orgId: string): string {
  const id = orgId.replaceAll("-", "").toLowerCase();
  return `${id}.${createHmac("sha256", secret).update(`${PURPOSE}:${id}`).digest("hex").slice(0, 32)}`;
}

function isOurs(address: string, secrets: string[]): boolean {
  const given = Buffer.from(address);
  return secrets.some((secret) => {
    const right = Buffer.from(mailboxAddress(secret, address.split(".")[0]));
    return right.length === given.length && timingSafeEqual(right, given);
  });
}

/** Slack's call, answered. Anything but a 200 makes Slack send it again, so a full or broken queue loses nothing. */
export async function takeLetter(request: Request, address: string, { secrets, put }: Mailbox): Promise<Response> {
  if (!isOurs(address, secrets)) return new Response(null, { status: 404 });
  const arrivedAt = Date.now() / 1000;
  const signature = request.headers.get("x-slack-signature");
  const signedAt = request.headers.get("x-slack-request-timestamp");
  if (!signature || !signedAt || signature.length > 200 || signedAt.length > 20) return new Response(null, { status: 400 });
  const body = await readUpTo(request, MOST);
  if (body === null) return new Response(null, { status: 413 });

  const challenge = challengeIn(body);
  if (challenge) return new Response(challenge, { headers: { "Content-Type": "text/plain", "X-Content-Type-Options": "nosniff" } });

  try {
    await put({ address, body: body.toString("base64"), signature, signedAt, arrivedAt });
  } catch {
    return new Response(null, { status: 503 });
  }
  return new Response(null, { status: 200 });
}

async function readUpTo(request: Request, most: number): Promise<Buffer | null> {
  if (Number(request.headers.get("content-length") ?? 0) > most) return null;
  const chunks: Uint8Array[] = [];
  let size = 0;
  const reader = request.body?.getReader();
  while (reader) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > most) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  return Buffer.concat(chunks);
}

/** When the address is put into the Slack app, Slack asks once whether it answers, by having a word sent back. */
function challengeIn(body: Buffer): string | null {
  if (body.length > 2_000 || !body.includes("url_verification")) return null;
  try {
    const asked: unknown = JSON.parse(body.toString("utf8"));
    const { type, challenge } = (asked ?? {}) as { type?: unknown; challenge?: unknown };
    return type === "url_verification" && typeof challenge === "string" && /^[\w.-]{1,200}$/.test(challenge) ? challenge : null;
  } catch {
    return null;
  }
}
