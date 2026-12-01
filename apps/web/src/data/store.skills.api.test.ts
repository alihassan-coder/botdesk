import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "./store";

/*
 * Skills (ADR 0025) when NEXT_PUBLIC_API_URL is set. fetch is faked per route ("METHOD path"),
 * so these never touch a network.
 */

const org = { id: "o1", name: "Zara's team", slug: "zara-team", role: "owner" };
const me = { user: { id: "u1", name: "Zara", email: "zara@example.com", handle: "zara" }, organizations: [org] };
const ORG = "/api/v1/orgs/o1";
const posts = {
  id: "s1", name: "launch-posts", description: "Writes launch posts.", source: "skills.sh", sourceRef: "acme/kit/launch-posts",
  files: [{ path: "SKILL.md", sizeBytes: 300 }], botIds: ["b1"], createdAt: "2026-12-01T09:00:00", updatedAt: "2026-12-01T09:00:00",
};
const replies = { ...posts, id: "s2", name: "replies", source: "custom", sourceRef: null, botIds: [] };

type Route = { status: number; body?: unknown };
let routes: Record<string, Route>;
let sent: { key: string; body: unknown }[];

beforeEach(async () => {
  vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test");
  sent = [];
  routes = {
    "POST /api/v1/auth/sign-in": { status: 200, body: me },
    [`GET ${ORG}/skills`]: { status: 200, body: [posts, replies] },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url.replace("http://api.test", "")}`;
      sent.push({ key, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const route = routes[key] ?? { status: 404, body: { detail: "Not found" } };
      return route.body === undefined ? new Response(null, { status: route.status }) : Response.json(route.body, { status: route.status });
    }),
  );
  await actions.signIn("zara@example.com", "long-enough");
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("Skills on the API", () => {
  it("entering an org drops the demo's skills; loading reads the library", async () => {
    expect(state().skills).toEqual({ status: "loading", items: [] });
    await actions.loadSkills();
    expect(state().skills.status).toBe("ready");
    expect(state().skills.items.map((s) => [s.name, s.source, s.sourceRef])).toEqual([
      ["launch-posts", "skills.sh", "acme/kit/launch-posts"],
      ["replies", "custom", undefined],
    ]);
    expect(state().skills.items[0].updatedAt).toBe("2026-12-01T09:00:00Z"); // SQLite times are UTC
  });

  it("a library that won't load says so, keeping nothing made up", async () => {
    routes[`GET ${ORG}/skills`] = { status: 500, body: { detail: "boom" } };
    await actions.loadSkills();
    expect(state().skills).toEqual({ status: "error", items: [] });
  });

  it("switching a skill on for a bot sends the bot's whole list, and shows it at once", async () => {
    await actions.loadSkills();
    routes[`PUT ${ORG}/bots/b1/skills`] = { status: 200, body: ["s1", "s2"] };
    const switched = actions.setBotSkill("b1", "s2", true);
    expect(state().skills.items.find((s) => s.id === "s2")?.botIds).toEqual(["b1"]); // before the API answers
    expect(await switched).toEqual({ ok: true });
    expect(sent.at(-1)).toEqual({ key: `PUT ${ORG}/bots/b1/skills`, body: { skillIds: ["s1", "s2"] } });
  });

  it("a switch the API refuses is put back", async () => {
    await actions.loadSkills();
    routes[`PUT ${ORG}/bots/b1/skills`] = { status: 404, body: { detail: "Some of those skills aren't in your library." } };
    const result = await actions.setBotSkill("b1", "s1", false);
    expect(result).toEqual({ ok: false, error: "Some of those skills aren't in your library." });
    expect(state().skills.items.find((s) => s.id === "s1")?.botIds).toEqual(["b1"]);
  });

  it("quick switches for one bot are saved in turn, and a refused one goes back alone", async () => {
    await actions.loadSkills();
    let calls = 0;
    const put = `PUT ${ORG}/bots/b1/skills`;
    vi.mocked(fetch).mockImplementation(async (url, init) => {
      const key = `${init?.method ?? "GET"} ${String(url).replace("http://api.test", "")}`;
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      sent.push({ key, body });
      if (key !== put) return Response.json(routes[key]?.body ?? { detail: "Not found" }, { status: routes[key]?.status ?? 404 });
      calls += 1;
      if (calls === 1) return Response.json({ detail: "Try again." }, { status: 409 }); // the first save is refused
      return Response.json(body.skillIds, { status: 200 });
    });
    const first = actions.setBotSkill("b1", "s1", false); // s1 off
    const second = actions.setBotSkill("b1", "s2", true); // s2 on, saved after the first
    expect(await first).toEqual({ ok: false, error: "Try again." });
    expect(await second).toEqual({ ok: true });
    const saves = sent.filter((s) => s.key === put).map((s) => s.body);
    expect(saves).toEqual([{ skillIds: ["s2"] }, { skillIds: ["s1", "s2"] }]); // the second carries s1 back on
    expect(state().skills.items.map((s) => [s.id, s.botIds])).toEqual([["s1", ["b1"]], ["s2", ["b1"]]]);
  });

  it("a new skill joins the library in name order", async () => {
    await actions.loadSkills();
    routes[`POST ${ORG}/skills`] = { status: 201, body: { ...replies, id: "s3", name: "bug-triage", instructions: "Steps." } };
    const result = await actions.createSkill({ name: "bug-triage", description: "Bugs.", instructions: "Steps." });
    expect(result).toEqual({ ok: true, skillId: "s3" });
    expect(state().skills.items.map((s) => s.name)).toEqual(["bug-triage", "launch-posts", "replies"]);
    expect(state().skills.items[0]).not.toHaveProperty("instructions");
  });

  it("skills.sh: search, preview, then import exactly what was previewed", async () => {
    await actions.loadSkills();
    routes[`GET ${ORG}/skills/search?q=code%20review`] = { status: 200, body: [{ ref: "acme/kit/code-review", name: "code-review", source: "acme/kit", installs: 1200 }] };
    routes[`POST ${ORG}/skills/preview`] = {
      status: 200,
      body: { ref: "acme/kit/code-review", name: "code-review", description: "Reviews code.", instructions: "# Review", files: [{ path: "SKILL.md", sizeBytes: 9 }], otherFiles: [], hash: "h1", taken: false },
    };
    routes[`POST ${ORG}/skills/import`] = { status: 201, body: { ...replies, id: "s4", name: "code-review", source: "skills.sh", sourceRef: "acme/kit/code-review", instructions: "# Review" } };

    const found = await actions.searchSkillsSh("code review");
    expect(found).toEqual({ ok: true, items: [{ ref: "acme/kit/code-review", name: "code-review", source: "acme/kit", installs: 1200 }] });
    const preview = await actions.previewSkillsSh("acme/kit/code-review");
    expect(preview.ok && preview.preview.hash).toBe("h1");
    expect(await actions.importSkillsSh("acme/kit/code-review", "h1")).toEqual({ ok: true, skillId: "s4" });
    expect(sent.at(-1)).toEqual({ key: `POST ${ORG}/skills/import`, body: { ref: "acme/kit/code-review", hash: "h1" } });
    expect(state().skills.items.map((s) => s.name)).toContain("code-review");
  });

  it("a skill that changed since its preview comes back as the API's reason", async () => {
    routes[`POST ${ORG}/skills/import`] = { status: 409, body: { detail: "This skill changed on skills.sh since you previewed it. Preview it again." } };
    expect(await actions.importSkillsSh("acme/kit/code-review", "old")).toEqual({
      ok: false,
      error: "This skill changed on skills.sh since you previewed it. Preview it again.",
    });
  });

  it("removing a skill takes it out of the library", async () => {
    await actions.loadSkills();
    routes[`DELETE ${ORG}/skills/s1`] = { status: 204 };
    expect(await actions.removeSkill("s1")).toEqual({ ok: true });
    expect(state().skills.items.map((s) => s.id)).toEqual(["s2"]);
  });
});
