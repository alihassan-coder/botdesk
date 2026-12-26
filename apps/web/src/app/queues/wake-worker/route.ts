import { handleCallback } from "@vercel/queue";

import { handBack, markOf, wakeWorker, workerSleeps } from "@/lib/wake-worker";

/**
 * An alarm rang (ADR 0061): something is due soon, or it's one of the four times a day that `vercel.json` wakes
 * the worker anyway. Or it's a new version's rehearsal, whose mark goes back to the API. The trigger there makes
 * this private on Vercel: only its queue can call it. When a step fails the message comes again every minute, until
 * it expires.
 */
export async function POST(request: Request) {
  if (!process.env.VERCEL) return new Response(null, { status: 404 });
  const receive = handleCallback(async (message: unknown) => {
    if (!workerSleeps(process.env)) return;
    await wakeWorker(process.env);
    const mark = markOf(message);
    if (mark) await handBack(process.env, mark);
  });
  return receive(request);
}
