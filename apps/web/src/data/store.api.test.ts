import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, isDemoMode, LEFT_CHAT_CHECK_MS, queuedRunOf } from "./store";
import { FakeEventSource } from "@/test/fake-event-source";

/*
 * The store when NEXT_PUBLIC_API_URL is set: auth and the organization come from the API.
 * fetch is faked per route, so these tests never touch a network.
 */

const org = { id: "o1", name: "Zara's team", slug: "zara-team", role: "owner" };
const me = { user: { id: "u1", name: "Zara", email: "zara@example.com", handle: "zara" }, organizations: [org] };
const members = [
  { ...me.user, role: "owner" },
  { id: "u2", name: "Omar", email: "omar@example.com", handle: "omar", role: "member" },
];

/** `wait`: the answer comes once it settles (a slow request). */
type Route = { status: number; body?: unknown; wait?: Promise<unknown> };
let routes: Record<string, Route>;
const calls: string[] = [];

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test");
  calls.length = 0;
  routes = {
    "GET /api/v1/auth/me": { status: 200, body: me },
    "POST /api/v1/auth/sign-in": { status: 200, body: me },
    "POST /api/v1/auth/sign-out": { status: 204 },
    "GET /api/v1/orgs/o1/members": { status: 200, body: members },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url.replace("http://api.test", "")}`;
      calls.push(key);
      const route = routes[key] ?? { status: 404, body: { detail: "Not found" } };
      await route.wait;
      return route.body === undefined ? new Response(null, { status: route.status }) : Response.json(route.body, { status: route.status });
    }),
  );
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const currentUser = () => state().users.find((u) => u.id === state().currentUserId);

describe("auth on the API", () => {
  it("signIn signs you in as the API's user, in your first organization, and loads its members", async () => {
    await expect(actions.signIn("zara@example.com", "long-enough")).resolves.toEqual({ ok: true });
    expect(state().authStatus).toBe("signed-in");
    expect(currentUser()).toMatchObject({ name: "Zara", role: "owner" });
    // An org sent without a ceiling has none; without chat history settings, summaries are on and messages kept.
    expect(state().org).toEqual({ id: "o1", name: "Zara's team", slug: "zara-team", maxSecurityLevel: "autonomous", historySummaries: true, historyRetentionDays: null, defaultModelId: null, checkersAnswered: true });
    await vi.waitFor(() => expect(state().users.map((u) => u.name)).toEqual(["Zara", "Omar"]));
    // The cookie is the session; nothing about it is kept in localStorage.
    expect(localStorage.getItem("botdesk.session")).toBeNull();
  });

  it("signIn shows the API's message when the password is wrong", async () => {
    routes["POST /api/v1/auth/sign-in"] = { status: 401, body: { detail: "That email and password don't match." } };
    await expect(actions.signIn("zara@example.com", "nope")).resolves.toEqual({ ok: false, error: "That email and password don't match." });
    expect(state().authStatus).not.toBe("signed-in");
  });

  it("restoreSession asks the API who you are", async () => {
    await actions.restoreSession();
    expect(state().authStatus).toBe("signed-in");

    routes["GET /api/v1/auth/me"] = { status: 401, body: { detail: "Sign in to continue." } };
    actions.reset();
    await actions.restoreSession();
    expect(state().authStatus).toBe("signed-out");
  });

  it("signOut ends the session on the API too", async () => {
    await actions.signIn("zara@example.com", "long-enough");
    await actions.signOut();
    expect(calls).toContain("POST /api/v1/auth/sign-out");
    expect(state().authStatus).toBe("signed-out");
  });
});

describe("organization on the API", () => {
  beforeEach(async () => {
    await actions.signIn("zara@example.com", "long-enough");
  });

  it("updateOrg saves on the API and shows what it saved", async () => {
    routes["PATCH /api/v1/orgs/o1"] = { status: 200, body: { ...org, name: "Zara Inc", slug: "zara-inc" } };
    await expect(actions.updateOrg({ name: "Zara Inc", slug: "zara-inc" })).resolves.toEqual({ ok: true });
    expect(state().org).toMatchObject({ name: "Zara Inc", slug: "zara-inc" });
  });

  it("updateOrg keeps the old name and explains when the address is taken", async () => {
    routes["PATCH /api/v1/orgs/o1"] = { status: 409, body: { detail: "That address is taken. Try another." } };
    await expect(actions.updateOrg({ slug: "taken" })).resolves.toEqual({ ok: false, error: "That address is taken. Try another." });
    expect(state().org.slug).toBe("zara-team");
  });
});

describe("members and invitations on the API", () => {
  const invite = { id: "i1", email: "new@example.com", role: "member", createdAt: "2026-11-12T08:00:00Z", expiresAt: "2026-11-19T08:00:00Z" };

  beforeEach(async () => {
    routes["GET /api/v1/orgs/o1/invitations"] = { status: 200, body: [] };
    await actions.signIn("zara@example.com", "long-enough");
    await vi.waitFor(() => expect(state().users).toHaveLength(2));
  });

  it("inviteMember returns the link to share and lists the invite as pending, without keeping the link", async () => {
    routes["POST /api/v1/orgs/o1/invitations"] = { status: 201, body: { ...invite, inviteUrl: "http://localhost:3000/invite/secret" } };
    await expect(actions.inviteMember("new@example.com", "member")).resolves.toEqual({ ok: true, inviteUrl: "http://localhost:3000/invite/secret" });
    expect(state().invitations).toEqual([invite]);
  });

  it("revokeInvitation removes the pending invite", async () => {
    routes["POST /api/v1/orgs/o1/invitations"] = { status: 201, body: { ...invite, inviteUrl: "x" } };
    routes["DELETE /api/v1/orgs/o1/invitations/i1"] = { status: 204 };
    await actions.inviteMember("new@example.com", "member");
    await expect(actions.revokeInvitation("i1")).resolves.toEqual({ ok: true });
    expect(state().invitations).toEqual([]);
  });

  it("changeMemberRole saves the role the API answers with, and explains a refusal", async () => {
    routes["PATCH /api/v1/orgs/o1/members/u2"] = { status: 200, body: { ...members[1], role: "admin" } };
    await expect(actions.changeMemberRole("u2", "admin")).resolves.toEqual({ ok: true });
    expect(state().users.find((u) => u.id === "u2")?.role).toBe("admin");

    routes["PATCH /api/v1/orgs/o1/members/u1"] = { status: 409, body: { detail: "An organization needs at least one owner." } };
    await expect(actions.changeMemberRole("u1", "member")).resolves.toEqual({ ok: false, error: "An organization needs at least one owner." });
    expect(currentUser()?.role).toBe("owner");
  });

  it("removeMember takes them off the list", async () => {
    routes["DELETE /api/v1/orgs/o1/members/u2"] = { status: 204 };
    await expect(actions.removeMember("u2")).resolves.toEqual({ ok: true });
    expect(state().users.map((u) => u.id)).toEqual(["u1"]);
  });

  it("acceptInvitation switches you to the org you joined, with your role there", async () => {
    const other = { id: "o2", name: "Globex", slug: "globex", role: "member" };
    routes["POST /api/v1/invitations/accept"] = { status: 200, body: other };
    routes["GET /api/v1/orgs/o2/members"] = { status: 200, body: [{ ...me.user, role: "member" }] };
    await expect(actions.acceptInvitation("secret")).resolves.toEqual({ ok: true });
    expect(state().org).toMatchObject({ id: "o2", name: "Globex" });
    expect(currentUser()?.role).toBe("member");
  });
});

describe("switching organizations on the API", () => {
  const globex = { id: "o2", name: "Globex", slug: "globex", role: "member" };

  beforeEach(() => {
    routes["GET /api/v1/auth/me"] = { status: 200, body: { ...me, organizations: [org, globex] } };
    routes["POST /api/v1/auth/sign-in"] = routes["GET /api/v1/auth/me"];
    routes["GET /api/v1/orgs/o2/members"] = { status: 200, body: [{ ...me.user, role: "member" }] };
  });

  it("lists every organization you belong to, starting in the first one", async () => {
    await actions.signIn("zara@example.com", "long-enough");
    expect(state().orgs.map((o) => [o.name, o.role])).toEqual([["Zara's team", "owner"], ["Globex", "member"]]);
    expect(state().org.id).toBe("o1");
  });

  it("a setting saved while you switch lands on the organization it was made in", async () => {
    await actions.signIn("zara@example.com", "long-enough");
    let answer = () => {};
    routes["PATCH /api/v1/orgs/o1"] = {
      status: 200,
      wait: new Promise<void>((resolve) => (answer = resolve)),
      body: { ...org, historyRetentionDays: 90 },
    };
    const saving = actions.setChatHistory({ historyRetentionDays: 90 });
    await actions.switchOrg("o2");
    answer();
    await expect(saving).resolves.toEqual({ ok: true });

    expect(state().org).toMatchObject({ id: "o2", historyRetentionDays: null });
    expect(state().orgs.find((o) => o.id === "o1")?.historyRetentionDays).toBe(90);
  });

  it("switchOrg makes it current, with your role there, loads its people, and is remembered", async () => {
    await actions.signIn("zara@example.com", "long-enough");
    await actions.switchOrg("o2");
    expect(state().org).toMatchObject({ id: "o2", name: "Globex" });
    expect(currentUser()?.role).toBe("member");
    expect(calls).toContain("GET /api/v1/orgs/o2/members");
    expect(localStorage.getItem("botdesk.org")).toBe("o2");

    // Next visit starts where you left off.
    actions.reset();
    await actions.restoreSession();
    expect(state().org.id).toBe("o2");
  });

  it("a link about one of your organizations opens that one, also when you sign in on the way, until you switch", async () => {
    localStorage.setItem("botdesk.org", "o1");
    window.history.replaceState(null, "", "/home?org=o2");
    await actions.restoreSession();
    expect(state().org.id).toBe("o2");
    await actions.switchOrg("o1");
    expect(location.pathname + location.search).toBe("/home");

    actions.reset();
    window.history.replaceState(null, "", `/sign-in?next=${encodeURIComponent("/home?org=o2")}`);
    await actions.signIn("zara@example.com", "long-enough");
    expect(state().org.id).toBe("o2");

    actions.reset();
    window.history.replaceState(null, "", "/home?org=o-not-yours");
    await actions.restoreSession();
    expect(state().org.id).toBe("o2"); // the one you used last
    window.history.replaceState(null, "", "/");
  });

  it("falls back to the first organization when the remembered one is gone", async () => {
    localStorage.setItem("botdesk.org", "o-you-left");
    await actions.restoreSession();
    expect(state().org.id).toBe("o1");
  });

  it("acceptInvitation adds the org to your list and remembers it", async () => {
    await actions.signIn("zara@example.com", "long-enough");
    const initech = { id: "o3", name: "Initech", slug: "initech", role: "admin" };
    routes["POST /api/v1/invitations/accept"] = { status: 200, body: initech };
    await actions.acceptInvitation("secret");
    expect(state().orgs.map((o) => o.id)).toEqual(["o1", "o2", "o3"]);
    expect(localStorage.getItem("botdesk.org")).toBe("o3");
  });
});

describe("bots on the API", () => {
  const scout = {
    id: "b1", name: "Scout", handle: "scout", role: "Research", description: "", instructions: "", avatarColor: "sky",
    modelId: "", securityLevel: "ask-before-acting", monthlyBudgetUsd: 50, status: "idle", createdAt: "2026-11-12T08:00:00Z",
  };
  const newBot = {
    name: "Writer", role: "Docs", description: "", avatarColor: "rose", instructions: "", modelId: "m_claude",
    securityLevel: "read-only", computerMode: "own", monthlyBudgetUsd: 20,
  } as const;

  const dm = (id: string, botId: string, title: string) => ({
    id, kind: "dm", title, botId, participants: [{ type: "user", id: "u1" }, { type: "bot", id: botId }],
    lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "",
  });

  beforeEach(async () => {
    routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [scout] };
    routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [dm("t1", "b1", "Scout")] };
    await actions.signIn("zara@example.com", "long-enough");
    await vi.waitFor(() => expect(state().bots.map((b) => b.name)).toEqual(["Scout"]));
  });

  it("the org's bots and your chats replace the demo's", () => {
    expect(state().threads).toEqual([expect.objectContaining({ id: "t1", kind: "dm", botId: "b1", title: "Scout" })]);
    expect(state().messages).toEqual([]);
    expect(state().approvals).toEqual([]);
  });

  it("createBot hires on the API and returns the new bot's chat", async () => {
    routes["POST /api/v1/orgs/o1/bots"] = { status: 201, body: { ...scout, id: "b2", name: "Writer", handle: "writer" } };
    routes["POST /api/v1/orgs/o1/threads/dm"] = { status: 200, body: dm("t2", "b2", "Writer") };
    const result = await actions.createBot(newBot);
    expect(result).toEqual({ ok: true, threadId: "t2" });
    expect(state().bots.map((b) => b.name)).toEqual(["Scout", "Writer"]);
    expect(state().threads.map((t) => t.id)).toEqual(["t1", "t2"]);
  });

  it("createBot explains a refusal and adds nothing", async () => {
    routes["POST /api/v1/orgs/o1/bots"] = { status: 422, body: { detail: "Give the bot a name." } };
    await expect(actions.createBot(newBot)).resolves.toEqual({ ok: false, error: "Give the bot a name." });
    expect(state().bots).toHaveLength(1);
  });

  it("editBot saves on the API and renames its chat, which the API doesn't do yet", async () => {
    routes["PATCH /api/v1/orgs/o1/bots/b1"] = { status: 200, body: { ...scout, name: "Scout Pro", handle: "scout-pro" } };
    await expect(actions.editBot("b1", { name: "Scout Pro" })).resolves.toEqual({ ok: true });
    expect(state().bots[0]).toMatchObject({ name: "Scout Pro", handle: "scout-pro" });
    expect(state().threads[0].title).toBe("Scout Pro");
  });

  it("removeBot deletes it and its chat; a refusal keeps it", async () => {
    routes["DELETE /api/v1/orgs/o1/bots/b1"] = { status: 403, body: { detail: "Only owners and admins can do that." } };
    await expect(actions.removeBot("b1")).resolves.toEqual({ ok: false, error: "Only owners and admins can do that." });
    expect(state().bots).toHaveLength(1);

    routes["DELETE /api/v1/orgs/o1/bots/b1"] = { status: 204 };
    await expect(actions.removeBot("b1")).resolves.toEqual({ ok: true });
    expect(state().bots).toEqual([]);
    expect(state().threads).toEqual([]);
  });

  it("switching org loads that org's bots instead", async () => {
    const globex = { id: "o2", name: "Globex", slug: "globex", role: "member" };
    routes["GET /api/v1/auth/me"] = { status: 200, body: { ...me, organizations: [org, globex] } };
    routes["GET /api/v1/orgs/o2/bots"] = { status: 200, body: [{ ...scout, id: "b9", name: "Globo" }] };
    await actions.restoreSession();
    await actions.switchOrg("o2");
    await vi.waitFor(() => expect(state().bots.map((b) => b.name)).toEqual(["Globo"]));
  });
});

describe("guest mode, even with the API set", () => {
  it("enterGuestMode opens the demo as Ali without calling the API, for this browser session", async () => {
    await actions.enterGuestMode();
    expect(calls).toEqual([]);
    expect(isDemoMode()).toBe(true);
    expect(state()).toMatchObject({ authStatus: "signed-in", guest: true });
    expect(currentUser()?.email).toBe("ali@acme.dev");
    expect(state().bots.some((b) => b.name === "Chief")).toBe(true);
    expect(sessionStorage.getItem("botdesk.guest")).toBe("1");
  });

  it("a reload stays in guest mode", async () => {
    sessionStorage.setItem("botdesk.guest", "1");
    await actions.restoreSession();
    expect(calls).toEqual([]);
    expect(state().guest).toBe(true);
  });

  it("signing out leaves guest mode and throws the demo away: with the API set, no demo data stays", async () => {
    await actions.enterGuestMode();
    await actions.removeBot("b_chief");
    await actions.signOut();
    expect(state()).toMatchObject({ authStatus: "signed-out", guest: false });
    expect(isDemoMode()).toBe(false);
    expect(sessionStorage.getItem("botdesk.guest")).toBeNull();
    expect(state()).toMatchObject({ bots: [], threads: [], messages: [], approvals: [], botsLoading: true });
    expect(calls).toEqual([]);
  });

  it("signing in for real after exploring never mixes in demo data", async () => {
    routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [] };
    await actions.enterGuestMode();
    await actions.signIn("zara@example.com", "long-enough");
    expect(state().guest).toBe(false);
    expect(state().org.id).toBe("o1");
    expect(calls).toContain("POST /api/v1/auth/sign-in");
    await vi.waitFor(() => expect(state().botsLoading).toBe(false));
    expect(state().bots).toEqual([]);
  });
});

describe("your profile on the API", () => {
  beforeEach(async () => {
    await actions.signIn("zara@example.com", "long-enough");
  });

  it("updateCurrentUser saves your name and handle as the API answers them", async () => {
    routes["PATCH /api/v1/auth/me"] = { status: 200, body: { ...me, user: { ...me.user, name: "Zara K", handle: "zara-k" } } };
    await expect(actions.updateCurrentUser({ name: "Zara K", handle: "zara-k" })).resolves.toEqual({ ok: true });
    expect(currentUser()).toMatchObject({ name: "Zara K", handle: "zara-k", role: "owner" });
  });

  describe("your time zone", () => {
    const here = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const signInWith = async (timezone?: string | null) => {
      routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...me, user: { ...me.user, timezone } } };
      routes["PATCH /api/v1/auth/me"] = { status: 500, body: { detail: "Broken." } };
      calls.length = 0;
      await expect(actions.signIn("zara@example.com", "long-enough")).resolves.toEqual({ ok: true });
    };

    it("is saved when the API doesn't have this browser's, and a failure is quiet", async () => {
      await signInWith(null);
      expect(calls).toContain("PATCH /api/v1/auth/me");
      await signInWith("Antarctica/Troll");
      expect(calls).toContain("PATCH /api/v1/auth/me");
      expect(state().authStatus).toBe("signed-in");
    });

    it("isn't sent again when it's the same, nor to an older API that doesn't know it", async () => {
      await signInWith(here);
      expect(calls).not.toContain("PATCH /api/v1/auth/me");
      await signInWith(undefined);
      expect(calls).not.toContain("PATCH /api/v1/auth/me");
    });
  });

  it("updateCurrentUser explains a taken handle and changes nothing", async () => {
    routes["PATCH /api/v1/auth/me"] = { status: 409, body: { detail: "@omar is taken. Try another." } };
    await expect(actions.updateCurrentUser({ handle: "omar" })).resolves.toEqual({ ok: false, error: "@omar is taken. Try another." });
    expect(currentUser()?.handle).toBe("zara");
  });

  it("changePassword sends both passwords and passes on a refusal", async () => {
    routes["POST /api/v1/auth/change-password"] = { status: 200, body: { message: "Password changed." } };
    await expect(actions.changePassword("old-one", "new-password")).resolves.toEqual({ ok: true });

    routes["POST /api/v1/auth/change-password"] = { status: 401, body: { detail: "Your current password isn't right." } };
    await expect(actions.changePassword("wrong", "new-password")).resolves.toEqual({ ok: false, error: "Your current password isn't right." });
  });
});

describe("chats on the API", () => {
  const scout = {
    id: "b1", name: "Scout", handle: "scout", role: "Research", description: "", instructions: "", avatarColor: "sky",
    modelId: "", securityLevel: "ask-before-acting", monthlyBudgetUsd: 50, status: "idle", createdAt: "2026-11-12T08:00:00Z",
  };
  const thread = (id: string, botId: string | null, kind = "dm") => ({
    id, kind, title: kind === "dm" ? "Old name" : "Launch", botId,
    participants: [{ type: "user", id: "u1" }, ...(botId ? [{ type: "bot", id: botId }] : [])],
    lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "",
  });
  const message = (id: string, text: string, author = { type: "user", id: "u1" }, createdAt = "2026-11-12T09:00:00Z") => ({
    id, threadId: "t1", author, parts: [{ type: "text", text }], status: "complete", createdAt,
  });
  const scoutSays = { type: "bot", id: "b1" };
  const texts = () =>
    state()
      .messages.filter((m) => m.threadId === "t1")
      .map((m) => (m.parts[0]?.type === "text" ? m.parts[0].text : m.parts[0]?.type));

  beforeEach(async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    FakeEventSource.last = null;
    routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [scout, { ...scout, id: "b2", name: "Writer" }] };
    routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [thread("t1", "b1"), thread("g1", null, "group")] };
    routes["POST /api/v1/orgs/o1/threads/dm"] = { status: 200, body: thread("t2", "b2") };
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [message("m1", "Hi Scout"), message("m2", "Hello!", scoutSays)] };
    await actions.signIn("zara@example.com", "long-enough");
    await vi.waitFor(() => expect(state().botsLoading).toBe(false));
  });

  it("lists your chats, opens a DM for a bot you haven't talked to yet, and names DMs after their bot", () => {
    expect(calls).toContain("POST /api/v1/orgs/o1/threads/dm");
    expect(state().threads.map((t) => [t.id, t.title])).toEqual([["t1", "Scout"], ["g1", "Launch"], ["t2", "Writer"]]);
  });

  it("createGroup starts the group on the API and puts it first in your chats", async () => {
    routes["POST /api/v1/orgs/o1/threads/groups"] = {
      status: 201,
      body: { ...thread("g2", null, "group"), title: "Research", participants: [{ type: "user", id: "u1" }, { type: "user", id: "u2" }, { type: "bot", id: "b1" }] },
    };
    const result = await actions.createGroup({ title: "Research", botIds: ["b1"], userIds: ["u2", "u1"] });

    expect(result).toEqual({ ok: true, threadId: "g2" });
    const request = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith("/threads/groups"))!;
    // You're added by the API as the creator, so you aren't sent.
    expect(JSON.parse(String(request[1]?.body))).toEqual({ title: "Research", botIds: ["b1"], userIds: ["u2"], leadBotId: "b1" });
    expect(state().threads[0]).toMatchObject({ id: "g2", kind: "group", title: "Research" });
  });

  it("setGroupLead changes the lead on the API, and clears it with null", async () => {
    routes["PUT /api/v1/orgs/o1/threads/g1/lead"] = { status: 200, body: { ...thread("g1", null, "group"), leadBotId: "b2" } };
    await expect(actions.setGroupLead("g1", "b2")).resolves.toEqual({ ok: true });
    expect(state().threads.find((t) => t.id === "g1")?.leadBotId).toBe("b2");

    routes["PUT /api/v1/orgs/o1/threads/g1/lead"] = { status: 200, body: { ...thread("g1", null, "group"), leadBotId: null } };
    await actions.setGroupLead("g1", null);
    expect(state().threads.find((t) => t.id === "g1")?.leadBotId).toBeUndefined();
    const bodies = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/g1/lead")).map(([, init]) => JSON.parse(String(init?.body)));
    expect(bodies).toEqual([{ botId: "b2" }, { botId: null }]);
  });

  it("setGroupLead passes on the API's refusal", async () => {
    routes["PUT /api/v1/orgs/o1/threads/g1/lead"] = { status: 403, body: { detail: "Only the group's creator, owners and admins can change its lead." } };
    await expect(actions.setGroupLead("g1", "b2")).resolves.toEqual({
      ok: false, error: "Only the group's creator, owners and admins can change its lead.",
    });
  });

  it("createGroup passes on the API's refusal and adds nothing", async () => {
    routes["POST /api/v1/orgs/o1/threads/groups"] = { status: 404, body: { detail: "Some of those people or bots aren't in this organization." } };
    const before = state().threads.length;
    await expect(actions.createGroup({ title: "Research", botIds: ["b9"], userIds: [] })).resolves.toEqual({
      ok: false, error: "Some of those people or bots aren't in this organization.",
    });
    expect(state().threads).toHaveLength(before);
  });

  it("opening a chat loads its messages and follows its live updates; closing stops following", async () => {
    const close = actions.openThread("t1");
    expect(state().threadLoads.t1?.status).toBe("loading");
    await vi.waitFor(() => expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: false }));
    expect(texts()).toEqual(["Hi Scout", "Hello!"]);
    expect(FakeEventSource.last?.url).toBe("http://api.test/api/v1/orgs/o1/threads/t1/events");
    expect(FakeEventSource.last?.init).toEqual({ withCredentials: true });
    close();
    expect(FakeEventSource.last?.closed).toBe(true);
  });

  const apiRun = (patch: Record<string, unknown> = {}) => ({
    id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status: "running", stepsUsed: 1,
    maxSteps: 10, maxSeconds: 300, error: null, createdAt: "2026-11-12T09:00:00Z", startedAt: "2026-11-12T09:00:01Z", finishedAt: null,
    ...patch,
  });

  it("a message waiting behind a working bot shows as queued, and Send now has the bot read it at its next step", async () => {
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200,
      body: { runs: [apiRun(), apiRun({ id: "r2", triggerMessageId: "m5", status: "queued", startedAt: null })], lastEventId: 0, replayFrom: 0 },
    };
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [message("m1", "Hi Scout"), message("m5", "Also check pricing")] };
    actions.openThread("t1");
    await vi.waitFor(() => expect(queuedRunOf(state(), "m5")).toEqual({ runId: "r2", botId: "b1", sendingNow: false }));
    expect(queuedRunOf(state(), "m1")).toBeUndefined(); // the one being answered isn't waiting

    routes["POST /api/v1/orgs/o1/runs/r2/send-now"] = { status: 200, body: apiRun({ id: "r2", status: "queued" }) };
    await expect(actions.sendQueuedNow("r2")).resolves.toEqual({ ok: true });
    expect(calls).toContain("POST /api/v1/orgs/o1/runs/r2/send-now");
    expect(queuedRunOf(state(), "m5")?.sendingNow).toBe(true);

    // The working bot takes it: its own run ends, and the message is marked read.
    const stream = FakeEventSource.last!;
    stream.emit("run_finished", { runId: "r2", data: { status: "cancelled" } });
    stream.emit("message_read", { runId: "r1", data: { messageId: "m5" } });
    expect(queuedRunOf(state(), "m5")).toBeUndefined();
    expect(state().messages.find((m) => m.id === "m5")?.readWhileWorking).toBe(true);
  });

  it("a message you queue while the bot works is known as waiting, until its own reply starts", async () => {
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    const stream = FakeEventSource.last!;
    stream.emit("run_started", { runId: "r1", data: { botId: "b1" } });
    routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 201, body: { ...message("m5", "Also check pricing"), runIds: ["r2"] } };

    actions.sendMessage("t1", "Also check pricing", [], "queue");
    await vi.waitFor(() => expect(queuedRunOf(state(), "m5")).toMatchObject({ runId: "r2", botId: "b1" }));

    stream.emit("run_finished", { runId: "r1", data: { status: "succeeded" } });
    stream.emit("run_started", { runId: "r2", data: { botId: "b1" } });
    expect(queuedRunOf(state(), "m5")).toBeUndefined();
  });

  it("a message for another bot than the one working isn't offered Send now: only its own bot could read it", async () => {
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200,
      body: { runs: [apiRun(), apiRun({ id: "r2", botId: "b2", triggerMessageId: "m5", status: "queued", startedAt: null })], lastEventId: 0, replayFrom: 0 },
    };
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [message("m1", "Hi Scout"), message("m5", "@writer a post")] };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().runs.some((r) => r.id === "r2" && r.queued)).toBe(true));
    expect(queuedRunOf(state(), "m5")).toBeUndefined();
  });

  it("Send now for a message no longer waiting says why", async () => {
    routes["POST /api/v1/orgs/o1/runs/r2/send-now"] = { status: 409, body: { detail: "This message isn't waiting any more." } };
    await expect(actions.sendQueuedNow("r2")).resolves.toEqual({ ok: false, error: "This message isn't waiting any more." });
  });

  it("opening a chat where a bot is mid-reply shows it thinking, and follows on from where the list left off", async () => {
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [apiRun()], lastEventId: 42, replayFrom: 30 } };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    expect(calls.indexOf("GET /api/v1/orgs/o1/threads/t1/runs?active=true")).toBeLessThan(calls.indexOf("GET /api/v1/orgs/o1/threads/t1/messages?limit=50"));
    expect(state().messages.at(-1)).toMatchObject({ id: "typing-r1", status: "streaming" });
    expect(state().bots[0]).toMatchObject({ status: "working", statusText: "Thinking…" });
    expect(state().runs).toMatchObject([{ id: "r1", threadId: "t1", botId: "b1" }]);

    // The stream replays the run from its start, so the reply has its words from the first one.
    expect(FakeEventSource.last?.url).toBe("http://api.test/api/v1/orgs/o1/threads/t1/events?after=30");
    const stream = FakeEventSource.last!;
    stream.emit("run_started", { id: 31, runId: "r1", data: { botId: "b1" } });
    stream.emit("message_delta", { id: 32, runId: "r1", data: { messageId: "m9", botId: "b1", text: "Looking " } });
    stream.emit("message_delta", { id: 43, runId: "r1", data: { messageId: "m9", botId: "b1", text: "now." } });
    expect(texts()).toEqual(["Hi Scout", "Hello!", "Looking now."]);
  });

  it("a run that starts while the chat is loading keeps its Stop button and busy bot", async () => {
    let answer = () => {};
    const slow = new Promise<void>((resolve) => (answer = resolve));
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 10, replayFrom: 10 } };
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = {
      status: 200, wait: slow, body: [message("m1", "Hi Scout"), message("m3", "Still there?", undefined, "2026-11-12T09:30:00Z")],
    };
    actions.openThread("t1");
    await vi.waitFor(() => expect(FakeEventSource.last?.url).toContain("after=10"));

    const stream = FakeEventSource.last!;
    stream.emit("run_started", { id: 11, runId: "r2", data: { botId: "b1" } });
    stream.emit("tool_started", { id: 12, runId: "r2", data: { toolExecutionId: "x1", tool: "demo.current_time", risk: "read", args: {} } });
    answer();
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));

    expect(state().runs).toMatchObject([{ id: "r2", botId: "b1" }]);
    expect(state().bots[0]).toMatchObject({ status: "working", statusText: "Thinking…" });
    // Its reply (with the tool line) stays, though the page has a message newer than it.
    expect(state().messages.at(-1)).toMatchObject({
      id: "typing-r2", parts: [{ type: "tool-call", toolExecutionId: "x1", status: "running" }, { type: "text", text: "" }],
    });
  });

  it("opening a chat with a stuck run shows the needs-attention notice, which Stop clears", async () => {
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200, body: { runs: [apiRun({ status: "needs_attention", error: "Check the outbox." })], lastEventId: 7 },
    };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().runs[0]?.status).toBe("needs_attention"));
    expect(state().runs[0].error).toBe("Check the outbox.");
    expect(state().bots[0]).toMatchObject({ status: "error", statusText: "Needs attention" });
    FakeEventSource.last!.emit("run_finished", { runId: "r1", data: { status: "cancelled" } });
    expect(state().runs).toEqual([]);
  });

  it("resolveRun answers a stuck run, and the bot carries on at once", async () => {
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200, body: { runs: [apiRun({ status: "needs_attention", error: "Check the outbox." })], lastEventId: 7 },
    };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().runs[0]?.status).toBe("needs_attention"));
    routes["POST /api/v1/orgs/o1/runs/r1/resolve"] = { status: 200, body: apiRun({ status: "needs_attention" }) };

    await expect(actions.resolveRun("r1", "not_done")).resolves.toEqual({ ok: true });

    const fetched = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith("/runs/r1/resolve"));
    expect(JSON.parse(String(fetched?.[1]?.body))).toEqual({ outcome: "not_done" });
    expect(state().runs[0]).toMatchObject({ id: "r1", status: "running", error: undefined });
    expect(state().bots[0]).toMatchObject({ status: "working", statusText: "Thinking…" });
  });

  it("resolveRun says why when the answer isn't taken, and the notice stays", async () => {
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200, body: { runs: [apiRun({ status: "needs_attention", error: "Check the outbox." })], lastEventId: 7 },
    };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().runs[0]?.status).toBe("needs_attention"));
    routes["POST /api/v1/orgs/o1/runs/r1/resolve"] = { status: 409, body: { detail: "This run isn't waiting for anyone to check on it." } };

    await expect(actions.resolveRun("r1", "done")).resolves.toEqual({ ok: false, error: "This run isn't waiting for anyone to check on it." });
    expect(state().runs[0]).toMatchObject({ id: "r1", status: "needs_attention" });
  });

  it("sendMessage shows your message at once, then the saved one, and knows a bot is replying", async () => {
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 201, body: { ...message("m3", "Find me leads"), runIds: ["r1"] } };

    actions.sendMessage("t1", "Find me leads");
    expect(texts()).toEqual(["Hi Scout", "Hello!", "Find me leads"]);
    expect(state().threads.find((t) => t.id === "t1")?.lastMessagePreview).toBe("Find me leads");
    await vi.waitFor(() => expect(state().messages.some((m) => m.id === "m3")).toBe(true));
    expect(texts()).toEqual(["Hi Scout", "Hello!", "Find me leads"]);
    // Its reply waits its turn until it starts; Send now acts on the message that started it.
    expect(state().runs).toEqual([{ id: "r1", threadId: "t1", triggerMessageId: "m3", queued: true }]);
  });

  it("a reply streams in: thinking, words, the saved message, done", async () => {
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    const stream = FakeEventSource.last!;

    stream.emit("run_started", { runId: "r1", data: { botId: "b1" } });
    expect(state().bots.find((b) => b.id === "b1")).toMatchObject({ status: "working", statusText: "Thinking…" });
    expect(state().messages.at(-1)).toMatchObject({ id: "typing-r1", status: "streaming" });

    stream.emit("message_delta", { runId: "r1", data: { messageId: "m9", botId: "b1", text: "On " } });
    stream.emit("message_delta", { runId: "r1", data: { messageId: "m9", botId: "b1", text: "it." } });
    expect(texts()).toEqual(["Hi Scout", "Hello!", "On it."]);
    expect(state().bots.find((b) => b.id === "b1")?.statusText).toBe("Replying…");

    stream.emit("message_saved", { runId: "r1", data: { message: message("m9", "On it.", scoutSays, "2026-11-12T09:00:02Z") } });
    stream.emit("run_finished", { runId: "r1", data: { status: "succeeded" } });
    expect(state().messages.at(-1)).toMatchObject({ id: "m9", status: "complete" });
    expect(state().runs).toEqual([]);
    expect(state().bots.find((b) => b.id === "b1")?.status).toBe("idle");
    expect(state().threads.find((t) => t.id === "t1")?.lastMessagePreview).toBe("On it.");
  });

  it("a reply that failed stays right after the message it answered when you come back to the chat", async () => {
    let close = actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    const stream = FakeEventSource.last!;
    stream.emit("run_started", { runId: "r1", data: { botId: "b1" } });
    stream.emit("run_failed", { runId: "r1", data: { status: "failed", error: "The model couldn't reply." } });
    stream.emit("message_saved", { data: { message: message("m3", "Try again", undefined, "2026-11-12T09:05:00Z") } });
    stream.emit("message_saved", { runId: "r2", data: { message: message("m4", "Done!", scoutSays, "2026-11-12T09:05:10Z") } });
    const live = state().messages.filter((m) => m.threadId === "t1").map((m) => m.id);
    expect(live).toEqual(["m1", "m2", "typing-r1", "m3", "m4"]);

    close();
    // The failure isn't a saved message: only this page knows it. Coming back, the API's page has the rest.
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = {
      status: 200,
      body: [message("m1", "Hi Scout"), message("m2", "Hello!", scoutSays), message("m3", "Try again", undefined, "2026-11-12T09:05:00Z"), message("m4", "Done!", scoutSays, "2026-11-12T09:05:10Z")],
    };
    close = actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    expect(state().messages.filter((m) => m.threadId === "t1").map((m) => m.id)).toEqual(live);
    close();
  });

  describe("a reply that ends after you left its chat", () => {
    const scoutBot = () => state().bots.find((b) => b.id === "b1");
    const chat = () => state().threads.find((t) => t.id === "t1");

    async function leaveWhileReplying() {
      const close = actions.openThread("t1");
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      FakeEventSource.last!.emit("run_started", { runId: "r1", data: { botId: "b1" } });
      expect(scoutBot()).toMatchObject({ status: "working", statusText: "Thinking…" });
      vi.useFakeTimers({ toFake: ["setTimeout", "setInterval"] });
      close(); // off to another chat: this one's stream closes
    }

    it("still lands: the bot is ready again and the chat shows the unread reply and its preview", async () => {
      await leaveWhileReplying();
      // Meanwhile on the API: Scout replied and its run ended.
      routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 50, replayFrom: 50 } };
      routes["GET /api/v1/orgs/o1/threads"] = {
        status: 200,
        body: [{ ...thread("t1", "b1"), lastMessageAt: "2026-11-12T09:00:20Z", lastMessagePreview: "On it.", unread: 1 }, thread("g1", null, "group"), thread("t2", "b2")],
      };
      await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS);
      await vi.waitFor(() => expect(scoutBot()?.status).toBe("idle"));
      expect(state().runs).toEqual([]);
      expect(chat()).toMatchObject({ unread: 1, lastMessagePreview: "On it." });
    });

    it("keeps checking while it's still going, then stops once it ends", async () => {
      await leaveWhileReplying();
      routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [apiRun()], lastEventId: 45, replayFrom: 30 } };
      await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS);
      expect(scoutBot()?.status).toBe("working");

      routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 50, replayFrom: 50 } };
      await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS);
      await vi.waitFor(() => expect(scoutBot()?.status).toBe("idle"));

      const asked = calls.filter((c) => c.includes("/threads/t1/runs")).length;
      await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS * 3);
      expect(calls.filter((c) => c.includes("/threads/t1/runs")).length).toBe(asked);
    });

    it("two bots at once: Writer works in its chat while Scout's reply lands in Scout's, and nothing mixes", async () => {
      await leaveWhileReplying(); // Scout is working in t1; you went to Writer's chat
      const botOf = (id: string) => state().bots.find((b) => b.id === id);
      const textsIn = (threadId: string) =>
        state().messages.filter((m) => m.threadId === threadId).map((m) => (m.parts[0]?.type === "text" ? m.parts[0].text : ""));
      routes["GET /api/v1/orgs/o1/threads/t2/messages?limit=50"] = { status: 200, body: [] };
      actions.openThread("t2");
      await vi.waitFor(() => expect(state().threadLoads.t2?.status).toBe("ready"));
      const writer = FakeEventSource.last!;
      expect(writer.url).toContain("/threads/t2/");
      writer.emit("run_started", { threadId: "t2", runId: "r2", data: { botId: "b2" } });
      writer.emit("message_delta", { threadId: "t2", runId: "r2", data: { messageId: "m20", botId: "b2", text: "Drafting" } });
      expect([botOf("b1")?.status, botOf("b2")?.status]).toEqual(["working", "working"]);

      // Scout finishes in its chat while you're in Writer's.
      routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 50, replayFrom: 50 } };
      await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS);
      await vi.waitFor(() => expect(botOf("b1")?.status).toBe("idle"));
      expect(botOf("b2")?.status).toBe("working"); // Writer is still at it
      expect(textsIn("t2")).toEqual(["Drafting"]);
      expect(textsIn("t1")).not.toContain("Drafting");

      writer.emit("message_saved", { threadId: "t2", runId: "r2", data: { message: { ...message("m20", "Draft ready.", { type: "bot", id: "b2" }), threadId: "t2" } } });
      writer.emit("run_finished", { threadId: "t2", runId: "r2", data: { status: "succeeded" } });
      expect(botOf("b2")?.status).toBe("idle");

      // Back to Scout's chat: its reply is there, and only its own messages.
      routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = {
        status: 200,
        body: [message("m1", "Hi Scout"), message("m2", "Hello!", scoutSays), message("m9", "On it.", scoutSays, "2026-11-12T09:00:20Z")],
      };
      actions.openThread("t1");
      await vi.waitFor(() => expect(textsIn("t1")).toEqual(["Hi Scout", "Hello!", "On it."]));
      expect(textsIn("t2")).toEqual(["Draft ready."]);
      expect(state().runs).toEqual([]);
    });

    it("coming back to the chat hands it back to its stream: no more checks", async () => {
      await leaveWhileReplying();
      routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [apiRun()], lastEventId: 45, replayFrom: 30 } };
      actions.openThread("t1");
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      const asked = calls.filter((c) => c.includes("/threads/t1/runs")).length;
      await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS * 3);
      expect(calls.filter((c) => c.includes("/threads/t1/runs")).length).toBe(asked);
    });
  });

  describe("unread counts", () => {
    const unreadOf = (id: string) => state().threads.find((t) => t.id === id)?.unread;
    const hide = (hidden: boolean) =>
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (hidden ? "hidden" : "visible") });
    afterEach(() => hide(false));

    it("the chat list shows each chat's unread count from the API", async () => {
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [{ ...thread("t1", "b1"), unread: 3 }, { ...thread("g1", null, "group"), unread: 0 }] };
      await actions.signOut();
      await actions.signIn("zara@example.com", "long-enough");
      await vi.waitFor(() => expect(unreadOf("t1")).toBe(3));
      expect(unreadOf("g1")).toBe(0);
    });

    it("viewing a chat marks it read on the API, and again when you come back to the tab", async () => {
      routes["POST /api/v1/orgs/o1/threads/t1/read"] = { status: 204 };
      const reads = () => calls.filter((c) => c === "POST /api/v1/orgs/o1/threads/t1/read").length;
      const stop = actions.viewThread("t1");
      expect(reads()).toBe(1);
      document.dispatchEvent(new Event("visibilitychange"));
      expect(reads()).toBe(2);
      stop();
      document.dispatchEvent(new Event("visibilitychange"));
      expect(reads()).toBe(2);
    });

    it("a reply in a chat you're looking at stays read; in a hidden tab it counts once, however often it's replayed", async () => {
      routes["POST /api/v1/orgs/o1/threads/t1/read"] = { status: 204 };
      const stopViewing = actions.viewThread("t1");
      actions.openThread("t1");
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      const stream = FakeEventSource.last!;
      const reads = () => calls.filter((c) => c === "POST /api/v1/orgs/o1/threads/t1/read").length;

      stream.emit("message_delta", { runId: "r1", data: { messageId: "m7", botId: "b1", text: "On it." } });
      stream.emit("message_saved", { runId: "r1", data: { message: message("m7", "On it.", scoutSays, "2026-11-12T09:00:02Z") } });
      expect(unreadOf("t1")).toBe(0);
      expect(reads()).toBe(2); // on view, then for the new reply

      hide(true);
      const reply = { message: message("m8", "Found 3.", scoutSays, "2026-11-12T09:00:03Z") };
      stream.emit("message_saved", { runId: "r2", data: reply });
      stream.emit("message_saved", { runId: "r2", data: reply }); // replayed after a reconnect
      expect(unreadOf("t1")).toBe(1);
      // Your own messages never count.
      stream.emit("message_saved", { data: { message: message("m9", "Thanks") } });
      expect(unreadOf("t1")).toBe(1);
      stopViewing();
    });

    it("messages replayed while a chat is still loading don't count", async () => {
      let answer = () => {};
      const slow = new Promise<void>((resolve) => (answer = resolve));
      routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, wait: slow, body: [message("m2", "Hello!", scoutSays)] };
      actions.openThread("t1");
      await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull());
      FakeEventSource.last!.emit("message_saved", { data: { message: message("m2", "Hello!", scoutSays) } });
      answer();
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      expect(unreadOf("t1")).toBe(0);
    });

    it("a reply in a chat you've moved away from counts as unread", async () => {
      actions.openThread("t1");
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      FakeEventSource.last!.emit("message_saved", { runId: "r1", data: { message: message("m7", "Done.", scoutSays, "2026-11-12T09:00:02Z") } });
      expect(unreadOf("t1")).toBe(1);
    });

    it("a chat left open on a desk isn't read by nobody: it is once you touch the page again", async () => {
      routes["POST /api/v1/orgs/o1/threads/t1/read"] = { status: 204 };
      const reads = () => calls.filter((c) => c === "POST /api/v1/orgs/o1/threads/t1/read").length;
      const stop = actions.viewThread("t1");
      actions.openThread("t1");
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      const now = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 61_000);

      FakeEventSource.last!.emit("message_saved", { runId: "r1", data: { message: message("m7", "Done.", scoutSays, "2026-11-12T09:00:02Z") } });
      expect([unreadOf("t1"), reads()]).toEqual([1, 1]);

      window.dispatchEvent(new Event("pointermove"));
      expect([unreadOf("t1"), reads()]).toEqual([0, 2]);
      now.mockRestore();
      stop();
    });

    it("refreshChats brings in new counts and chats from the API, except for the chat you're looking at", async () => {
      routes["POST /api/v1/orgs/o1/threads/g1/read"] = { status: 204 };
      const stop = actions.viewThread("g1");
      routes["GET /api/v1/orgs/o1/threads"] = {
        status: 200,
        body: [{ ...thread("t1", "b1"), unread: 2 }, { ...thread("g1", null, "group"), unread: 5 }, { ...thread("t2", "b2"), unread: 0 }],
      };
      await actions.refreshChats();
      expect(unreadOf("t1")).toBe(2);
      expect(unreadOf("g1")).toBe(0);
      expect(state().threads.find((t) => t.id === "t1")?.title).toBe("Scout");
      stop();
    });

    it("a chat opened in a background tab isn't read until you look at it", async () => {
      routes["POST /api/v1/orgs/o1/threads/t1/read"] = { status: 204 };
      const reads = () => calls.filter((c) => c === "POST /api/v1/orgs/o1/threads/t1/read").length;
      hide(true);
      const stop = actions.viewThread("t1");
      expect(reads()).toBe(0);
      hide(false);
      document.dispatchEvent(new Event("visibilitychange"));
      expect(reads()).toBe(1);
      stop();
    });

    it("a chat list that was on its way doesn't undo what happened meanwhile", async () => {
      // Asked for before you read t1, before a group was started, and before t1's newest message.
      let answer = () => {};
      const slow = new Promise<void>((resolve) => (answer = resolve));
      routes["GET /api/v1/orgs/o1/threads"] = {
        status: 200, wait: slow, body: [{ ...thread("t1", "b1"), unread: 4 }, { ...thread("g1", null, "group"), unread: 1 }],
      };
      routes["POST /api/v1/orgs/o1/threads/t1/read"] = { status: 204 };
      routes["POST /api/v1/orgs/o1/threads/groups"] = { status: 201, body: { ...thread("g2", null, "group"), title: "New team" } };
      const refreshed = actions.refreshChats();
      await vi.waitFor(() => expect(calls).toContain("GET /api/v1/orgs/o1/threads"));
      actions.markRead("t1");
      await actions.createGroup({ title: "New team", botIds: ["b1"], userIds: [] });
      routes["GET /api/v1/orgs/o1/threads/g1/messages?limit=50"] = { status: 200, body: [] };
      actions.openThread("g1");
      await vi.waitFor(() => expect(state().threadLoads.g1?.status).toBe("ready"));
      FakeEventSource.last!.emit("message_saved", {
        threadId: "g1", data: { message: { ...message("m5", "Shipped.", scoutSays, "2026-11-12T10:00:00Z"), threadId: "g1" } },
      });
      answer();
      await refreshed;

      expect(unreadOf("t1")).toBe(0);
      expect(state().threads.find((t) => t.id === "g2")?.title).toBe("New team");
      expect(state().threads.find((t) => t.id === "g1")).toMatchObject({ lastMessagePreview: "Shipped.", lastMessageAt: "2026-11-12T10:00:00Z" });
    });

    it("a chat the API no longer lists leaves, once the list was asked for after it", async () => {
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [thread("t1", "b1")] };
      await actions.refreshChats();
      expect(state().threads.map((t) => t.id)).toEqual(["t1"]);
    });
  });

  describe("managing a group", () => {
    const group = (patch: Record<string, unknown> = {}) => ({ ...thread("g1", null, "group"), ...patch });

    it("renameGroup saves the name on the API", async () => {
      routes["PATCH /api/v1/orgs/o1/threads/g1"] = { status: 200, body: group({ title: "Launch week" }) };
      await expect(actions.renameGroup("g1", "  Launch week ")).resolves.toEqual({ ok: true });
      expect(state().threads.find((t) => t.id === "g1")?.title).toBe("Launch week");
      const request = vi.mocked(fetch).mock.calls.find(([url, init]) => String(url).endsWith("/threads/g1") && init?.method === "PATCH")!;
      expect(JSON.parse(String(request[1]?.body))).toEqual({ title: "Launch week" });
    });

    it("renameGroup refuses an empty name without asking the API", async () => {
      await expect(actions.renameGroup("g1", "  ")).resolves.toEqual({ ok: false, error: "Give the group a name." });
    });

    it("addToGroup and removeFromGroup change who's in it, keeping your unread count", async () => {
      const withScout = [{ type: "user", id: "u1" }, { type: "user", id: "u2" }, { type: "bot", id: "b1" }];
      routes["POST /api/v1/orgs/o1/threads/g1/participants"] = { status: 200, body: group({ participants: withScout, leadBotId: "b1" }) };
      await expect(actions.addToGroup("g1", { userIds: ["u2"], botIds: ["b1"] })).resolves.toEqual({ ok: true });
      expect(state().threads.find((t) => t.id === "g1")?.participants).toEqual(withScout);

      routes["DELETE /api/v1/orgs/o1/threads/g1/participants/bot/b1"] = { status: 200, body: group({ participants: withScout.slice(0, 2), leadBotId: null }) };
      await expect(actions.removeFromGroup("g1", { type: "bot", id: "b1" })).resolves.toEqual({ ok: true });
      expect(state().threads.find((t) => t.id === "g1")?.participants).toEqual(withScout.slice(0, 2));
      expect(state().threads.find((t) => t.id === "g1")?.leadBotId).toBeUndefined();
    });

    it("a refusal is passed on", async () => {
      const refused = "Only the group's creator, owners and admins can change it.";
      routes["DELETE /api/v1/orgs/o1/threads/g1/participants/user/u2"] = { status: 403, body: { detail: refused } };
      await expect(actions.removeFromGroup("g1", { type: "user", id: "u2" })).resolves.toEqual({ ok: false, error: refused });
    });

    it("a group you're removed from leaves your chat list as soon as its stream says so", async () => {
      routes["GET /api/v1/orgs/o1/threads/g1/messages?limit=50"] = { status: 200, body: [] };
      actions.openThread("g1");
      await vi.waitFor(() => expect(state().threadLoads.g1?.status).toBe("ready"));
      FakeEventSource.last!.emit("thread_updated", { threadId: "g1", data: { thread: group({ title: "Renamed" }) } });
      expect(state().threads.find((t) => t.id === "g1")?.title).toBe("Renamed");
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [thread("t1", "b1")] };
      FakeEventSource.last!.emit("thread_updated", { threadId: "g1", data: { thread: group({ participants: [{ type: "user", id: "u2" }] }) } });
      expect(state().threads.some((t) => t.id === "g1")).toBe(false); // at once, before the chat list answers
      await vi.waitFor(() => expect(calls.filter((c) => c === "GET /api/v1/orgs/o1/threads").length).toBeGreaterThan(1));
      expect(state().threads.some((t) => t.id === "g1")).toBe(false);
    });

    it("the chat list brings back a group you were removed from and added back to", async () => {
      routes["GET /api/v1/orgs/o1/threads/g1/messages?limit=50"] = { status: 200, body: [] };
      actions.openThread("g1");
      await vi.waitFor(() => expect(state().threadLoads.g1?.status).toBe("ready"));
      const back = group({ participants: [{ type: "user", id: "u1" }, { type: "user", id: "u2" }] });
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [thread("t1", "b1"), back] };
      FakeEventSource.last!.emit("thread_updated", { threadId: "g1", data: { thread: group({ participants: [{ type: "user", id: "u2" }] }) } });
      expect(state().threads.some((t) => t.id === "g1")).toBe(false);
      await vi.waitFor(() => expect(state().threads.find((t) => t.id === "g1")?.participants).toEqual(back.participants));
    });

    it("an old removal replayed as the group opens never drops it", async () => {
      // A run still going started before you were removed and added back, so opening the group
      // replays both changes (their ids are at or below the list's lastEventId).
      routes["GET /api/v1/orgs/o1/threads/g1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 50, replayFrom: 40 } };
      routes["GET /api/v1/orgs/o1/threads/g1/messages?limit=50"] = { status: 200, body: [] };
      const back = group({ participants: [{ type: "user", id: "u1" }, { type: "user", id: "u2" }] });
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [thread("t1", "b1"), back] };
      actions.openThread("g1");
      await vi.waitFor(() => expect(state().threadLoads.g1?.status).toBe("ready"));
      FakeEventSource.last!.emit("thread_updated", { id: 41, threadId: "g1", data: { thread: group({ participants: [{ type: "user", id: "u2" }] }) } });
      expect(state().threads.some((t) => t.id === "g1")).toBe(true);
      FakeEventSource.last!.emit("thread_updated", { id: 42, threadId: "g1", data: { thread: back } });
      await vi.waitFor(() => expect(calls.filter((c) => c === "GET /api/v1/orgs/o1/threads").length).toBeGreaterThan(1));
      expect(state().threads.find((t) => t.id === "g1")?.participants).toEqual(back.participants);
    });

    it("leaving a group takes you out on the API and drops it from your list", async () => {
      routes["DELETE /api/v1/orgs/o1/threads/g1/participants/user/u1"] = { status: 200, body: group({ participants: [{ type: "user", id: "u2" }] }) };
      await expect(actions.leaveGroup("g1")).resolves.toEqual({ ok: true });
      expect(state().threads.some((t) => t.id === "g1")).toBe(false);
    });

    it("a group you left while a chat list was on its way doesn't come back from it", async () => {
      let answer = () => {};
      const slow = new Promise<void>((resolve) => (answer = resolve));
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, wait: slow, body: [thread("t1", "b1"), group()] };
      routes["DELETE /api/v1/orgs/o1/threads/g1/participants/user/u1"] = { status: 200, body: group({ participants: [{ type: "user", id: "u2" }] }) };
      const refreshed = actions.refreshChats();
      await vi.waitFor(() => expect(calls).toContain("GET /api/v1/orgs/o1/threads"));
      await actions.removeFromGroup("g1", { type: "user", id: "u1" });
      answer();
      await refreshed;
      expect(state().threads.some((t) => t.id === "g1")).toBe(false);
    });

    it("a removed bot's DM doesn't come back from a chat list that was on its way", async () => {
      let answer = () => {};
      const slow = new Promise<void>((resolve) => (answer = resolve));
      routes["GET /api/v1/orgs/o1/threads"] = { status: 200, wait: slow, body: [thread("t1", "b1"), group()] };
      routes["DELETE /api/v1/orgs/o1/bots/b1"] = { status: 204 };
      const refreshed = actions.refreshChats();
      await vi.waitFor(() => expect(calls).toContain("GET /api/v1/orgs/o1/threads"));
      await expect(actions.removeBot("b1")).resolves.toEqual({ ok: true });
      answer();
      await refreshed;
      expect(state().threads.some((t) => t.id === "t1")).toBe(false);
    });
  });

  describe("handoffs (ADR 0014)", () => {
    const card = (taskId: string, toBotId: string) => ({
      type: "handoff", taskId, fromBotId: "b1", toBotId, task: `Task for ${toBotId}`, status: "queued",
      resultMessageId: null, resultPreview: null, error: null, errorCode: null,
    });
    const handoffMessage = { ...message("m5", "I'll ask the team.", scoutSays), parts: [{ type: "text", text: "I'll ask the team." }, card("k1", "b2"), card("k2", "b2")] };
    const task = (id: string, patch: Record<string, unknown>) => ({
      id, threadId: "t1", parentRunId: "r1", childRunId: `c-${id}`, messageId: "m5", fromBotId: "b1", toBotId: "b2", task: `Task for b2`,
      status: "queued", resultMessageId: null, resultPreview: null, error: null, errorCode: null,
      createdAt: "2026-11-12T09:00:01Z", startedAt: null, finishedAt: null, deadlineAt: "2026-11-12T10:00:01Z", ...patch,
    });
    const cards = () => state().messages.find((m) => m.id === "m5")?.parts.flatMap((p) => (p.type === "handoff" ? [p] : []));

    it("a bot hands off and waits; the cards move on live; it resumes with a new message", async () => {
      actions.openThread("t1");
      await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
      const stream = FakeEventSource.last!;

      stream.emit("run_started", { runId: "r1", data: { botId: "b1" } });
      stream.emit("message_saved", { runId: "r1", data: { message: handoffMessage } });
      stream.emit("run_waiting_handoff", { runId: "r1", data: { status: "waiting_handoff", taskIds: ["k1", "k2"] } });
      expect(state().runs).toMatchObject([{ id: "r1", status: "waiting_handoff", taskIds: ["k1", "k2"] }]);
      expect(state().bots.find((b) => b.id === "b1")).toMatchObject({ status: "working", statusText: "Waiting on teammates" });
      expect(cards()?.map((p) => p.status)).toEqual(["queued", "queued"]);

      // The child runs are ordinary runs; their tasks' updates come on the parent.
      stream.emit("task_updated", { runId: "r1", data: { task: task("k1", { status: "working" }) } });
      stream.emit("task_updated", { runId: "r1", data: { task: task("k1", { status: "done", resultMessageId: "m6", resultPreview: "Found 3 leads." }) } });
      stream.emit("task_updated", { runId: "r1", data: { task: task("k1", { status: "working" }) } }); // a late, older copy
      stream.emit("task_updated", { runId: "r1", data: { task: task("k2", { status: "failed", error: "Writer reached its budget.", errorCode: "budget" }) } });
      expect(cards()).toEqual([
        expect.objectContaining({ taskId: "k1", status: "done", resultMessageId: "m6", resultPreview: "Found 3 leads." }),
        expect.objectContaining({ taskId: "k2", status: "failed", error: "Writer reached its budget.", errorCode: "budget" }),
      ]);
      expect(cards()?.[0]).not.toHaveProperty("error");

      stream.emit("run_resumed", { runId: "r1", data: { botId: "b1", after: "tasks" } });
      expect(state().messages.at(-1)).toMatchObject({ id: "typing-r1", status: "streaming" });
      expect(state().bots.find((b) => b.id === "b1")?.statusText).toBe("Thinking…");
      stream.emit("message_delta", { runId: "r1", data: { messageId: "m7", botId: "b1", text: "Here's the plan." } });
      stream.emit("message_saved", { runId: "r1", data: { message: message("m7", "Here's the plan.", scoutSays, "2026-11-12T09:05:00Z") } });
      stream.emit("run_finished", { runId: "r1", data: { status: "succeeded" } });

      expect(texts()).toEqual(["Hi Scout", "Hello!", "I'll ask the team.", "Here's the plan."]);
      expect(state().runs).toEqual([]);
      expect(state().bots.find((b) => b.id === "b1")?.status).toBe("idle");
    });

    it("opening a chat where a bot waits on its tasks shows it waiting, with the cards as saved", async () => {
      routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [apiRun({ status: "waiting_handoff" })], lastEventId: 9, replayFrom: 9 } };
      routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [message("m1", "Plan it"), { ...handoffMessage, parts: [card("k1", "b2")] }] };
      actions.openThread("t1");
      await vi.waitFor(() => expect(state().runs[0]?.status).toBe("waiting_handoff"));
      expect(state().messages.some((m) => m.id === "typing-r1")).toBe(false);
      expect(cards()).toEqual([{ type: "handoff", taskId: "k1", fromBotId: "b1", toBotId: "b2", task: "Task for b2", status: "queued" }]);

      // Stop works on a waiting run.
      routes["POST /api/v1/orgs/o1/runs/r1/cancel"] = { status: 200, body: {} };
      await expect(actions.stopRun("r1")).resolves.toEqual({ ok: true });
      FakeEventSource.last!.emit("task_updated", { runId: "r1", data: { task: task("k1", { status: "cancelled", error: "Cancelled: Scout stopped before it finished." }) } });
      FakeEventSource.last!.emit("run_finished", { runId: "r1", data: { status: "cancelled" } });
      expect(cards()?.[0]).toMatchObject({ status: "cancelled", error: "Cancelled: Scout stopped before it finished." });
      expect(state().runs).toEqual([]);
    });

    it("listens for the new event kinds", async () => {
      const added: string[] = [];
      class Recording extends FakeEventSource {
        addEventListener(kind: string, listener: (event: MessageEvent<string>) => void) {
          added.push(kind);
          super.addEventListener(kind, listener);
        }
      }
      vi.stubGlobal("EventSource", Recording);
      actions.openThread("t1");
      await vi.waitFor(() => expect(added).toEqual(expect.arrayContaining(["task_updated", "run_waiting_handoff"])));
    });
  });

  it("a message that can't be sent stays, marked with why", async () => {
    routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 404, body: { detail: "Chat not found." } };
    actions.sendMessage("t1", "Anyone there?");
    await vi.waitFor(() => expect(state().messages.at(-1)).toMatchObject({ status: "error", error: "Not sent. Chat not found." }));
  });

  it("a message isn't called unsent when the database stopped answering: it may have been saved", async () => {
    const unsure = "BotDesk's database stopped answering. Check whether this was saved before you try again.";
    routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 503, body: { detail: unsure, code: "database_unavailable" } };
    actions.sendMessage("t1", "Anyone there?");
    await vi.waitFor(() => expect(state().messages.at(-1)).toMatchObject({ status: "error", error: unsure }));
  });

  it("stopReplies cancels the runs in progress in that chat", async () => {
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    FakeEventSource.last!.emit("run_started", { runId: "r1", data: { botId: "b1" } });
    routes["POST /api/v1/orgs/o1/runs/r1/cancel"] = { status: 200, body: {} };
    await expect(actions.stopReplies("t1")).resolves.toEqual({ ok: true });
    expect(calls).toContain("POST /api/v1/orgs/o1/runs/r1/cancel");
  });

  it("loadOlderMessages puts the page before the oldest message at the top", async () => {
    const newest = Array.from({ length: 50 }, (_, i) => message(`n${i}`, `New ${i}`, undefined, `2026-11-12T10:${String(i).padStart(2, "0")}:00Z`));
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: newest };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: true }));

    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50&before=2026-11-12T10%3A00%3A00Z"] = { status: 200, body: [message("o1", "Old")] };
    await expect(actions.loadOlderMessages("t1")).resolves.toEqual({ ok: true });
    expect(texts().slice(0, 2)).toEqual(["Old", "New 0"]);
    expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: false });
  });

  it("a reply that goes out again is shown as it is now, or waits for its page when that isn't loaded", async () => {
    const newest = Array.from({ length: 50 }, (_, i) => message(`n${i}`, `New ${i}`, scoutSays, `2026-11-12T10:${String(i).padStart(2, "0")}:00Z`));
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: newest };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: true }));
    const stream = FakeEventSource.last!;

    stream.emit("message_saved", { data: { message: { ...newest[3], parts: [{ type: "text", text: "New 3, undone" }] } } });
    stream.emit("message_saved", { data: { message: message("o1", "From long ago", scoutSays) } });
    expect(texts()).toHaveLength(50);
    expect(texts()[3]).toBe("New 3, undone");
  });

  it("loadOlderMessages pages by the oldest message's time and id, so messages written together aren't skipped", async () => {
    const oldest = "0b8c2a52-0d6a-4c3e-9a51-6c9f3e8f1a01";
    const newest = Array.from({ length: 50 }, (_, i) =>
      message(i === 0 ? oldest : `n${i}`, `New ${i}`, undefined, `2026-11-12T10:${String(i).padStart(2, "0")}:00Z`),
    );
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: newest };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: true }));

    routes[`GET /api/v1/orgs/o1/threads/t1/messages?limit=50&before=2026-11-12T10%3A00%3A00Z&beforeId=${oldest}`] = {
      status: 200,
      body: [message("o1", "Written at the same moment")],
    };
    await expect(actions.loadOlderMessages("t1")).resolves.toEqual({ ok: true });
    expect(texts().slice(0, 2)).toEqual(["Written at the same moment", "New 0"]);
  });

  it("loadOlderMessages asked again while a page is on its way loads it once", async () => {
    const newest = Array.from({ length: 50 }, (_, i) => message(`n${i}`, `New ${i}`, undefined, `2026-11-12T10:${String(i).padStart(2, "0")}:00Z`));
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: newest };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: true }));

    let land = () => {};
    const older = "GET /api/v1/orgs/o1/threads/t1/messages?limit=50&before=2026-11-12T10%3A00%3A00Z";
    routes[older] = { status: 200, wait: new Promise<void>((resolve) => (land = resolve)), body: [message("o1", "Old")] };
    const first = actions.loadOlderMessages("t1");
    const second = actions.loadOlderMessages("t1");
    land();
    await expect(Promise.all([first, second])).resolves.toEqual([{ ok: true }, { ok: true }]);
    expect(calls.filter((c) => c === older)).toHaveLength(1);
    expect(texts().filter((t) => t === "Old")).toHaveLength(1);
  });
});

describe("approvals on the API", () => {
  const scout = {
    id: "b1", name: "Scout", handle: "scout", role: "Research", description: "", instructions: "", avatarColor: "sky",
    modelId: "", securityLevel: "ask-before-acting", monthlyBudgetUsd: 50, status: "idle", createdAt: "2026-11-12T08:00:00Z",
  };
  const dm = {
    id: "t1", kind: "dm", title: "Scout", botId: "b1", participants: [{ type: "user", id: "u1" }, { type: "bot", id: "b1" }],
    lastMessageAt: "2026-11-12T08:00:00Z", lastMessagePreview: "",
  };
  const approval = (patch: Record<string, unknown> = {}) => ({
    id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "demo.send_email",
    title: "Send an email", summary: "Send an email to sara@acme.dev: Launch", riskClass: "external-send",
    reason: "level=Ask before acting · risk=external-send · tainted=no → ask", tainted: false,
    args: { to: "sara@acme.dev", subject: "Launch", body: "" }, finalArgs: null, argsSchema: null,
    preview: [{ label: "To", value: "sara@acme.dev" }], status: "pending",
    requestedAt: "2026-11-12T09:00:01Z", expiresAt: "2026-11-15T09:00:01Z", decidedAt: null, decidedBy: null,
    ...patch,
  });
  const decided = (status: string, patch: Record<string, unknown> = {}) =>
    approval({ status, decidedAt: "2026-11-12T09:05:00Z", decidedBy: { id: "u2", name: "Omar" }, ...patch });
  const stored = () => state().approvals.find((a) => a.id === "a1");
  const body = (path: string) => JSON.parse(String(vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith(path))![1]?.body));

  beforeEach(async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    routes["GET /api/v1/orgs/o1/bots"] = { status: 200, body: [scout] };
    routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [dm] };
    routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
    routes["GET /api/v1/orgs/o1/approvals?status=all&limit=30"] = { status: 200, body: [approval()] };
    routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [approval()] };
    await actions.signIn("zara@example.com", "long-enough");
    await vi.waitFor(() => expect(state().botsLoading).toBe(false));
  });

  it("loadApprovals fills the Approvals page from the list", async () => {
    await expect(actions.loadApprovals()).resolves.toEqual({ ok: true });
    expect(stored()).toMatchObject({ status: "pending", runId: "r1", riskClass: "external-send", expiresAt: "2026-11-15T09:00:01Z" });
  });

  describe("the Approvals page's history, a page at a time", () => {
    const listKey = (params: Record<string, string>) => `GET /api/v1/orgs/o1/approvals?${new URLSearchParams(params)}`;
    const old = (i: number) =>
      decided("approved", { id: `d${i}`, requestedAt: `2026-11-1${i < 30 ? 1 : 0}T08:${String(59 - (i % 30)).padStart(2, "0")}:00Z` });
    const pageOne = Array.from({ length: 30 }, (_, i) => old(i));

    it("brings what waits and the newest 30 decided, then pages back from the last one until a short page", async () => {
      routes[listKey({ status: "all", limit: "30" })] = { status: 200, body: pageOne };
      const next = listKey({ status: "all", limit: "30", before: pageOne[29].requestedAt, beforeId: "d29" });
      routes[next] = { status: 200, body: [old(30), old(31)] };

      await expect(actions.loadApprovals()).resolves.toEqual({ ok: true });
      expect(state().approvals).toHaveLength(31); // a1 waiting, and 30 decided
      expect(state().approvalHistory.all).toMatchObject({ hasMore: true, loading: false });

      await expect(actions.loadMoreApprovals()).resolves.toEqual({ ok: true });
      expect(state().approvals.map((a) => a.id)).toEqual(expect.arrayContaining(["d30", "d31"]));
      expect(state().approvalHistory.all).toMatchObject({ hasMore: false, loading: false });

      const asked = calls.length;
      await actions.loadMoreApprovals(); // that was everything: nothing more is asked
      expect(calls.length).toBe(asked);
    });

    it("asked twice while a page is on its way, it's asked for once", async () => {
      routes[listKey({ status: "all", limit: "30" })] = { status: 200, body: pageOne };
      await actions.loadApprovals();
      const next = listKey({ status: "all", limit: "30", before: pageOne[29].requestedAt, beforeId: "d29" });
      routes[next] = { status: 200, body: [old(30)] };
      await Promise.all([actions.loadMoreApprovals(), actions.loadMoreApprovals()]);
      expect(calls.filter((c) => c === next)).toHaveLength(1);
    });

    it("filtered by a bot, that bot's history is paged on its own", async () => {
      routes[listKey({ status: "all", limit: "30" })] = { status: 200, body: [] };
      await actions.loadApprovals();
      routes[listKey({ status: "all", botId: "b1", limit: "30" })] = { status: 200, body: [old(40)] };
      await actions.loadMoreApprovals("b1");
      expect(state().approvalHistory.b1).toMatchObject({ hasMore: false });
      expect(state().approvals.some((a) => a.id === "d40")).toBe(true);
    });

    it("a page that fails keeps what's there and says why; trying again picks up where it stopped", async () => {
      routes[listKey({ status: "all", limit: "30" })] = { status: 200, body: pageOne };
      await actions.loadApprovals();
      const next = listKey({ status: "all", limit: "30", before: pageOne[29].requestedAt, beforeId: "d29" });
      routes[next] = { status: 500, body: { detail: "The server had a problem." } };
      await expect(actions.loadMoreApprovals()).resolves.toEqual({ ok: false, error: "The server had a problem." });
      expect(state().approvalHistory.all).toMatchObject({ hasMore: true, loading: false, error: "The server had a problem." });
      expect(state().approvals).toHaveLength(31);

      routes[next] = { status: 200, body: [old(30)] };
      await expect(actions.loadMoreApprovals()).resolves.toEqual({ ok: true });
      expect(state().approvalHistory.all).toMatchObject({ hasMore: false });
      expect(state().approvalHistory.all.error).toBeUndefined();
    });
  });

  it("approving sends the decision and shows who decided", async () => {
    await actions.loadApprovals();
    routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: decided("approved", { decidedBy: { id: "u1", name: "Zara" } }) };
    await expect(actions.decideApproval("a1", "approve")).resolves.toEqual({ ok: true });
    expect(body("/approvals/a1/decide")).toEqual({ decision: "approve" });
    expect(stored()).toMatchObject({ status: "approved", decidedBy: "u1", decidedByName: "Zara" });
  });

  it("an edit sends the edited arguments", async () => {
    await actions.loadApprovals();
    const editedArgs = { to: "sara@acme.dev", subject: "Launch day", body: "" };
    routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: decided("edited", { finalArgs: editedArgs }) };
    await actions.decideApproval("a1", "approve", editedArgs);
    expect(body("/approvals/a1/decide")).toEqual({ decision: "approve", editedArgs });
    expect(stored()).toMatchObject({ status: "edited", finalArgs: editedArgs });
  });

  it("409: someone decided first, so the approval is fetched again and the card shows what happened", async () => {
    await actions.loadApprovals();
    routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 409, body: { detail: "This approval was already decided." } };
    routes["GET /api/v1/orgs/o1/approvals/a1"] = { status: 200, body: decided("denied") };
    await expect(actions.decideApproval("a1", "approve")).resolves.toEqual({
      ok: false, error: "This approval was already decided.", reason: "conflict", status: "denied",
    });
    expect(stored()).toMatchObject({ status: "denied", decidedByName: "Omar" });
  });

  it("409 while it still waits (the tool went away) isn't a conflict, so an edit can be kept", async () => {
    await actions.loadApprovals();
    routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 409, body: { detail: "This tool isn't available any more." } };
    routes["GET /api/v1/orgs/o1/approvals/a1"] = { status: 200, body: approval() };
    await expect(actions.decideApproval("a1", "approve", { to: "sara@acme.dev" })).resolves.toEqual({
      ok: false, error: "This tool isn't available any more.", status: "pending",
    });
    expect(stored()?.status).toBe("pending");
  });

  it("400: the edited arguments don't fit, and nothing changes", async () => {
    await actions.loadApprovals();
    const detail = "Those changes don't fit this action: to: value is not a valid email address";
    routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 400, body: { detail } };
    await expect(actions.decideApproval("a1", "approve", { to: "nope", subject: "Launch" })).resolves.toEqual({ ok: false, error: detail, reason: "invalid" });
    expect(stored()?.status).toBe("pending");
  });

  it("refreshPendingApprovals adds new requests and re-checks ones decided elsewhere", async () => {
    await actions.refreshPendingApprovals();
    expect(stored()?.status).toBe("pending");

    routes["GET /api/v1/orgs/o1/approvals?status=pending"] = { status: 200, body: [approval({ id: "a2" })] };
    routes["GET /api/v1/orgs/o1/approvals/a1"] = { status: 200, body: decided("expired", { decidedBy: null }) };
    await actions.refreshPendingApprovals({ force: true });
    expect(stored()?.status).toBe("expired");
    expect(state().approvals.filter((a) => a.status === "pending").map((a) => a.id)).toEqual(["a2"]);
  });

  it("checks asked for at once (the poll, a chat's events) share one request", async () => {
    const asked = () => calls.filter((key) => key === "GET /api/v1/orgs/o1/approvals?status=pending").length;
    const before = asked();
    await Promise.all([actions.refreshPendingApprovals(), actions.refreshPendingApprovals(), actions.refreshPendingApprovals()]);
    expect(asked()).toBe(before + 1);
    await actions.refreshPendingApprovals(); // a moment later: still fresh
    expect(asked()).toBe(before + 1);
    await actions.refreshPendingApprovals({ force: true }); // an event says something changed
    expect(asked()).toBe(before + 2);
  });

  it("opening a chat with a waiting approval shows its card and the bot waiting", async () => {
    routes["GET /api/v1/orgs/o1/approvals?status=all&threadId=t1"] = { status: 200, body: [approval()] };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    expect(state().messages.at(-1)).toMatchObject({ id: "typing-r1", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "" }] });
    expect(state().bots[0]).toMatchObject({ status: "waiting-approval", statusText: "Waiting for approval" });
  });

  it("a chat reloaded while its run waits for approval follows on from now, and the run picks up from there", async () => {
    // The API doesn't replay a paused run (`replayFrom` is `lastEventId`): the list and the card rebuild it.
    const pausedRun = {
      id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status: "waiting_approval", stepsUsed: 1,
      maxSteps: 10, maxSeconds: 300, error: null, createdAt: "2026-11-12T09:00:00Z", startedAt: "2026-11-12T09:00:01Z", finishedAt: null,
    };
    routes["GET /api/v1/orgs/o1/approvals?status=all&threadId=t1"] = { status: 200, body: [approval()] };
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200, body: { runs: [pausedRun], lastEventId: 40, replayFrom: 40 },
    };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    expect(FakeEventSource.last?.url).toBe("http://api.test/api/v1/orgs/o1/threads/t1/events?after=40");
    expect(state().runs).toMatchObject([{ id: "r1", status: "waiting_approval" }]);
    expect(state().messages.at(-1)).toMatchObject({ id: "typing-r1", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "" }] });
    expect(state().bots[0]).toMatchObject({ status: "waiting-approval", statusText: "Waiting for approval" });

    const stream = FakeEventSource.last!;
    stream.emit("approval_decided", { id: 41, runId: "r1", data: { approval: decided("approved") } });
    stream.emit("run_resumed", { id: 42, runId: "r1", data: { botId: "b1" } });
    expect(state().bots[0]).toMatchObject({ status: "working", statusText: "Thinking…" });
    stream.emit("message_delta", { id: 43, runId: "r1", data: { messageId: "m9", botId: "b1", text: "Sent." } });
    expect(state().messages.at(-1)).toMatchObject({ parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "Sent." }] });
  });

  it("a slow pending list after you approved doesn't bring the buttons back", async () => {
    await actions.loadApprovals();
    routes["POST /api/v1/orgs/o1/approvals/a1/decide"] = { status: 200, body: decided("approved", { decidedBy: { id: "u1", name: "Zara" } }) };
    await actions.decideApproval("a1", "approve");
    await actions.refreshPendingApprovals(); // still answers with the pending copy
    await actions.loadApprovals();
    expect(stored()?.status).toBe("approved");
  });

  it("opening a chat whose waiting approval's run has ended doesn't leave a run waiting", async () => {
    routes["GET /api/v1/orgs/o1/approvals?status=all&threadId=t1"] = { status: 200, body: [approval()] };
    routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 3 } };
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    expect(state().runs).toEqual([]);
    expect(state().bots[0]).toMatchObject({ status: "idle" });
  });

  it("live: a request pauses the bot, a decision resumes it, needs-attention can be stopped", async () => {
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    const stream = FakeEventSource.last!;

    stream.emit("run_started", { runId: "r1", data: { botId: "b1" } });
    stream.emit("approval_requested", { runId: "r1", data: { approval: approval() } });
    expect(stored()?.status).toBe("pending");
    expect(state().bots[0]).toMatchObject({ status: "waiting-approval", statusText: "Waiting for approval" });
    // The sidebar count is refreshed at once too.
    await vi.waitFor(() => expect(calls).toContain("GET /api/v1/orgs/o1/approvals?status=pending"));

    stream.emit("approval_decided", { runId: "r1", data: { approval: decided("approved") } });
    stream.emit("run_resumed", { runId: "r1", data: { botId: "b1" } });
    expect(stored()?.status).toBe("approved");
    expect(state().bots[0]).toMatchObject({ status: "working", statusText: "Thinking…" });

    stream.emit("run_needs_attention", { runId: "r1", data: { status: "needs_attention", error: "Check the outbox." } });
    expect(state().bots[0]).toMatchObject({ status: "error", statusText: "Needs attention" });
    routes["POST /api/v1/orgs/o1/runs/r1/cancel"] = { status: 200, body: {} };
    await expect(actions.stopRun("r1")).resolves.toEqual({ ok: true });

    stream.emit("run_finished", { runId: "r1", data: { status: "cancelled" } });
    expect(state().bots[0]).toMatchObject({ status: "idle" });
  });
});
