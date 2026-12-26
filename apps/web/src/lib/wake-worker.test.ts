import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "@/app/queues/wake-worker/route";
import { wakeWorker, workerSleeps } from "@/lib/wake-worker";

// The queue's own part (whose message is it, tell Vercel it was received) is the package's.
vi.mock("@vercel/queue", () => ({
  handleCallback: (handler: (message: unknown) => Promise<void>) => async (request: Request) =>
    handler(await request.json()).then(
      () => new Response(null, { status: 204 }),
      () => new Response(null, { status: 500 }),
    ),
}));

const TOKEN = "test-vercel-token-not-real-1234";
const SETTINGS = {
  VERCEL: "1",
  WORKER_SLEEPS: "true",
  VERCEL_WORKER_TOKEN: TOKEN,
  VERCEL_PROJECT_ID: "prj_test",
  VERCEL_REGION: "sin1",
  API_SERVICE_URL: "https://api.internal.test/",
};

function vercelAnswers(answer: () => Promise<Response>) {
  const asked = vi.fn<typeof fetch>(answer);
  vi.stubGlobal("fetch", asked);
  return asked;
}

const yes = async () => Response.json({ ok: true });
/** A schedule of `vercel.json` sends whatever Vercel likes. */
const alarm = (message: unknown = null) =>
  new Request("https://botdesk.test/queues/wake-worker", { method: "POST", body: JSON.stringify(message) });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("wakeWorker", () => {
  it("asks for one worker", async () => {
    const asked = vercelAnswers(yes);
    await wakeWorker({ ...SETTINGS, VERCEL_TEAM_ID: "team_test" });

    const [url, request] = asked.mock.calls[0];
    expect(String(url)).toBe("https://api.vercel.com/v1/projects/prj_test/daemons/worker/instances?teamId=team_test");
    expect(request?.method).toBe("PUT");
    expect(request?.body).toBe('{"sin1":1}');
    expect(new Headers(request?.headers).get("Authorization")).toBe(`Bearer ${TOKEN}`);
  });

  it("says that it failed, without the token", async () => {
    vercelAnswers(async () => new Response(`No such token: ${TOKEN}`, { status: 403 }));
    await expect(wakeWorker(SETTINGS)).rejects.toThrow(/^The worker couldn't be woken: Vercel answered 403\.$/);
    vercelAnswers(() => Promise.reject(new Error(`Bad header: ${TOKEN}`)));
    await expect(wakeWorker(SETTINGS)).rejects.toThrow(/^The worker couldn't be woken: Vercel answered nothing\.$/);
    await expect(wakeWorker({ ...SETTINGS, VERCEL_WORKER_TOKEN: "" })).rejects.toThrow("VERCEL_WORKER_TOKEN");
  });

  it("reads the setting as the API does", () => {
    for (const on of ["true", "True", "1", "on"]) expect(workerSleeps({ WORKER_SLEEPS: on })).toBe(true);
    for (const off of ["", "false", "0", undefined]) expect(workerSleeps({ WORKER_SLEEPS: off })).toBe(false);
  });
});

describe("the alarm", () => {
  function on(settings: Record<string, string>) {
    for (const name of Object.keys(SETTINGS)) vi.stubEnv(name, settings[name] ?? "");
  }

  it("wakes the worker, and comes again when it couldn't", async () => {
    on(SETTINGS);
    const asked = vercelAnswers(yes);
    expect((await POST(alarm())).status).toBe(204);
    expect(asked).toHaveBeenCalledTimes(1);
    vercelAnswers(async () => new Response(null, { status: 500 }));
    expect((await POST(alarm())).status).toBe(500);
  });

  it("hands a rehearsal's mark back to the API, once the worker was really asked for", async () => {
    on(SETTINGS);
    const asked = vercelAnswers(yes);
    expect((await POST(alarm({ due: "2026-12-26T09:00:00Z", mark: "dpl_test:some-mark" }))).status).toBe(204);
    expect(asked.mock.calls.map(([url]) => new URL(String(url)).host)).toEqual(["api.vercel.com", "api.internal.test"]);
    const [url, request] = asked.mock.calls[1];
    expect(String(url)).toBe("https://api.internal.test/api/v1/health/worker/alarm");
    expect(request?.method).toBe("POST");
    expect(JSON.parse(String(request?.body))).toEqual({ mark: "dpl_test:some-mark" });
    expect(new Headers(request?.headers).get("Authorization")).toBeNull();

    const refused = vercelAnswers(async () => new Response(null, { status: 403 }));
    expect((await POST(alarm({ mark: "dpl_test:some-mark" }))).status).toBe(500);
    expect(refused).toHaveBeenCalledTimes(1);
  });

  it("comes again when the API didn't take the mark", async () => {
    on(SETTINGS);
    vercelAnswers(async () => new Response(null, { status: 503 })).mockImplementationOnce(yes);
    expect((await POST(alarm({ mark: "dpl_test:some-mark" }))).status).toBe(500);
    on({ ...SETTINGS, API_SERVICE_URL: "" });
    vercelAnswers(yes);
    expect((await POST(alarm({ mark: "dpl_test:some-mark" }))).status).toBe(500);
  });

  it("does nothing where the worker is always on, and isn't there on other servers", async () => {
    const asked = vercelAnswers(yes);
    on({ ...SETTINGS, WORKER_SLEEPS: "false" });
    expect((await POST(alarm())).status).toBe(204);
    on({ ...SETTINGS, VERCEL: "" });
    expect((await POST(alarm())).status).toBe(404);
    expect(asked).not.toHaveBeenCalled();
  });
});
