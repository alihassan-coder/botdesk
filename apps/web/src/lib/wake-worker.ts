const PATIENCE_MS = 10_000;

type Settings = Record<string, string | undefined>;

/** Whether this server's worker sleeps (ADR 0061), read as the API reads it. */
export function workerSleeps(env: Settings): boolean {
  return /^(1|true|t|yes|y|on)$/i.test(env.WORKER_SLEEPS ?? "");
}

/**
 * Asks Vercel for one worker: the alarm's half of `apps/api/src/core/vercel.py`, and the only place in the web
 * app that uses `VERCEL_WORKER_TOKEN`. That token can put new code on the server, so it's in no log and no error.
 * Asking twice changes nothing.
 */
export async function wakeWorker(env: Settings): Promise<void> {
  const { VERCEL_PROJECT_ID: project, VERCEL_REGION: region, VERCEL_TEAM_ID: team, VERCEL_WORKER_TOKEN: token } = env;
  if (!project || !region || !token) {
    throw new Error("The worker can't be woken: VERCEL_WORKER_TOKEN, VERCEL_PROJECT_ID or VERCEL_REGION is missing.");
  }
  const url = new URL(`https://api.vercel.com/v1/projects/${project}/daemons/worker/instances`);
  if (team) url.searchParams.set("teamId", team);
  const answer = await fetch(url, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ [region]: 1 }),
    signal: AbortSignal.timeout(PATIENCE_MS),
  }).catch(() => null); // what went wrong may quote the header
  if (!answer?.ok) throw new Error(`The worker couldn't be woken: Vercel answered ${answer?.status ?? "nothing"}.`);
}
