import { handleCallback } from "@vercel/queue";

import { wakeWorker, workerSleeps } from "@/lib/wake-worker";

/**
 * An alarm rang (ADR 0061): something is due soon, or it's one of the four times a day that `vercel.json` wakes
 * the worker anyway. The trigger there makes this private on Vercel: only its queue can call it. When waking fails
 * the message comes again every minute, until it expires.
 */
export async function POST(request: Request) {
  if (!process.env.VERCEL) return new Response(null, { status: 404 });
  const receive = handleCallback(async () => {
    if (workerSleeps(process.env)) await wakeWorker(process.env);
  });
  return receive(request);
}
