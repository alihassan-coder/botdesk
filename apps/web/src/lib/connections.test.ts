import { describe, expect, it } from "vitest";
import type { AccountConnection, Bot, BotToolPlugin, BotTools, ServerConnector } from "@/data/types";
import { accessLabel, accountFor, bindableConnections, botsForAccount, callbackOutcome, newestAccount, oauthReturnPath, ownerLabel, ownerOf, returnLabel, splitConnectors } from "./connections";

const account = (patch: Partial<AccountConnection>): AccountConnection => ({
  id: "c1", connectorId: "gmail", ownerKind: "member", ownerUserId: "u1", ownerBotId: null, authType: "oauth2",
  accountLabel: "zara@example.com", scopes: [], status: "active", statusReason: null, createdAt: "2026-11-15T00:00:00Z", lastUsedAt: null,
  ...patch,
});

describe("connections", () => {
  it("names access levels, capitalising unknown ones", () => {
    expect(accessLabel("read")).toBe("Read only");
    expect(accessLabel("full")).toBe("Read, organise, draft and send");
    expect(accessLabel("admin")).toBe("Admin");
  });

  it("maps the callback's result and code to a message, unknown codes to the generic one", () => {
    expect(callbackOutcome("connected", null, "gmail")).toEqual({ ok: true, connectorId: "gmail" });
    expect(callbackOutcome("error", "denied", null)).toEqual({ ok: false, message: "You cancelled signing in, so nothing was connected." });
    expect(callbackOutcome("error", "expired", null)).toMatchObject({ message: expect.stringContaining("took too long") });
    expect(callbackOutcome("error", "<script>", null)).toMatchObject({ message: "Couldn't finish connecting the app. Try again." });
    expect(callbackOutcome(null, null, null)).toMatchObject({ ok: false });
  });

  it("goes back after signing in only to a page on this site, never the callback itself", () => {
    expect(oauthReturnPath("/chat/t1")).toBe("/chat/t1");
    expect(oauthReturnPath("/apps?tab=mcp")).toBe("/apps?tab=mcp");
    for (const unsafe of [null, "", "chat/t1", "https://evil.com", "//evil.com", "/\\evil.com", "/\t/evil.com", "/\n/evil.com", "javascript:alert(1)"]) {
      expect(oauthReturnPath(unsafe)).toBe("/apps");
    }
    expect(oauthReturnPath("/apps/callback?result=connected")).toBe("/apps");
  });

  it("names the page it goes back to", () => {
    expect(returnLabel("/apps")).toBe("Connect apps");
    expect(returnLabel("/apps?tab=mcp")).toBe("Connect apps");
    expect(returnLabel("/chat/t1")).toBe("the chat");
    expect(returnLabel("/home")).toBe("your chats");
    expect(returnLabel("/bots/b1")).toBe("where you were");
  });

  it("says whose account it is", () => {
    const bots = (id: string) => (id === "b1" ? "Scout" : undefined);
    expect(ownerLabel(account({}), "u1", bots)).toBe("Just you");
    expect(ownerLabel(account({ ownerUserId: "u2" }), "u1", bots)).toBe("Another member");
    expect(ownerLabel(account({ ownerKind: "bot", ownerUserId: null, ownerBotId: "b1" }), "u1", bots)).toBe("Scout");
    expect(ownerLabel(account({ ownerKind: "org", ownerUserId: null }), "u1", bots)).toBe("Organization");
    expect(ownerOf(account({ ownerKind: "bot", ownerBotId: "b1" }))).toEqual({ kind: "bot", botId: "b1" });
  });

  it("offers a bot only active accounts that are yours, its own or the organization's", () => {
    const accounts = [
      account({ id: "mine" }),
      account({ id: "theirs", ownerUserId: "u2" }),
      account({ id: "scouts", ownerKind: "bot", ownerUserId: null, ownerBotId: "b1" }),
      account({ id: "other-bot", ownerKind: "bot", ownerUserId: null, ownerBotId: "b2" }),
      account({ id: "org", ownerKind: "org", ownerUserId: null }),
      account({ id: "broken", status: "needs_reconnect" }),
      account({ id: "slack", connectorId: "slack" }),
    ];
    expect(bindableConnections(accounts, "gmail", "b1", "u1").map((c) => c.id)).toEqual(["mine", "scouts", "org"]);
  });
});

describe("the account a new bot gets", () => {
  const orgs = account({ id: "org", ownerKind: "org", ownerUserId: null });

  it("is yours first, and the organization's only when you may give it", () => {
    expect(accountFor([orgs, account({ id: "mine" })], "gmail", "b1", { id: "u1", role: "member" })?.id).toBe("mine");
    expect(accountFor([orgs], "gmail", "b1", { id: "u1", role: "admin" })?.id).toBe("org");
    expect(accountFor([orgs], "gmail", "b1", { id: "u1", role: "member" })).toBeUndefined();
  });
});

describe("what works first on Connect apps", () => {
  const app = (id: string, patch: Partial<ServerConnector>) => ({ id, name: id, authType: "oauth2", setup: "ready", ...patch }) as ServerConnector;
  const ids = (split: ReturnType<typeof splitConnectors>) => ({ works: split.works.map((c) => c.id), builtIn: split.builtIn.map((c) => c.id), more: split.more.map((c) => c.id) });

  it("is what you can just sign in to, or that's connected already; the rest needs more", () => {
    const apps = [
      app("gmail", {}), app("drive", { setup: "not-configured" }), app("notes", { authType: null }),
      app("crm", { authType: "api_key" }), app("tracker", { authType: "api_key" }), app("demo", { authType: "api_key" }),
    ];
    expect(ids(splitConnectors(apps, [account({ connectorId: "tracker" })]))).toEqual({ works: ["gmail", "tracker"], builtIn: ["notes"], more: ["drive", "crm", "demo"] });
  });
});

describe("which bots may use a new account", () => {
  const bot = (id: string) => ({ id, name: id }) as Bot;
  const gmail = (enabled: boolean, connectionId: string | null = null): BotTools => ({ status: "ready", plugins: [{ pluginId: "gmail", enabled, connectionId } as BotToolPlugin] });
  const suggested = (rows: ReturnType<typeof botsForAccount>) => rows.filter((r) => r.suggested).map((r) => r.bot.id);

  it("suggests the bots that were waiting for one, and leaves those with another account alone", () => {
    const rows = botsForAccount(account({}), [bot("waiting"), bot("off"), bot("busy")], { waiting: gmail(true), off: gmail(false), busy: gmail(true, "c9") });
    expect(suggested(rows)).toEqual(["waiting"]);
    expect(rows.find((r) => r.bot.id === "busy")?.hasOther).toBe(true);
  });

  it("doesn't guess for an app with a key, which may be on for every bot from the start", () => {
    const rows = botsForAccount(account({ authType: "api_key" }), [bot("a"), bot("b")], { a: gmail(true), b: gmail(true) });
    expect(suggested(rows)).toEqual([]);
  });

  it("suggests your only bot, and knows when a bot has the account already", () => {
    expect(suggested(botsForAccount(account({}), [bot("b1")], {}))).toEqual(["b1"]);
    expect(botsForAccount(account({}), [bot("b1")], { b1: gmail(true, "c1") })[0]).toMatchObject({ has: true, suggested: false });
  });

  it("offers a bot's own account to that bot only", () => {
    expect(botsForAccount(account({ ownerKind: "bot", ownerBotId: "b2" }), [bot("b1"), bot("b2")], {}).map((r) => r.bot.id)).toEqual(["b2"]);
  });

  it("is about the newest account you may use", () => {
    const accounts = [account({ id: "old" }), account({ id: "new", createdAt: "2026-12-01T00:00:00Z" }), account({ id: "theirs", ownerUserId: "u2", createdAt: "2026-12-05T00:00:00Z" })];
    expect(newestAccount(accounts, "gmail", "u1")?.id).toBe("new");
  });
});
