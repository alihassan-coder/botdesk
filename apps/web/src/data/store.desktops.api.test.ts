import { describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { claudeCode, unlinkedComputer, useFakeDesktopApp } from "@/test/desktop-app";
import { signInOnApi, withFakeApi } from "@/test/fake-api";

/** A desktop as the API sends it (DesktopOut). */
const apiDesktop = (id: string, name: string) => ({
  id, name, platform: "win32", appVersion: "0.2.0", online: false, lastSeenAt: null, createdAt: "2026-12-18T09:58:00Z", tokenHint: "x9Qa",
  agents: [claudeCode],
});
const TOKEN = "bdd_test-desktop-token-not-real-1234";

describe("your desktops on the API (ADR 0033)", () => {
  const api = withFakeApi();
  const app = useFakeDesktopApp();

  it("Use this computer makes a desktop named after it and hands the token to the app, never to the page", async () => {
    app.install();
    api.routes["POST /api/v1/desktops"] = { status: 201, body: { desktop: apiDesktop("d1", "ALI-PC"), token: TOKEN } };
    await signInOnApi();

    await expect(actions.linkThisComputer()).resolves.toEqual({ ok: true });

    expect(api.sent.find((r) => r.key === "POST /api/v1/desktops")?.body).toEqual({ name: "ALI-PC", platform: "win32", appVersion: "0.2.0" });
    expect(app.localAgents.link).toHaveBeenCalledWith({ desktopId: "d1", token: TOKEN, apiOrigin: "http://api.test" });
    expect(state().desktops.items.map((d) => d.name)).toEqual(["ALI-PC"]);
    expect(JSON.stringify(state())).not.toContain(TOKEN);
  });

  it("when the app won't take the link, the desktop is deleted again and the app's reason is shown", async () => {
    app.install();
    api.routes["POST /api/v1/desktops"] = { status: 201, body: { desktop: apiDesktop("d1", "ALI-PC"), token: TOKEN } };
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    app.localAgents.link.mockRejectedValueOnce(new Error("Error invoking remote method 'local-agents:link': Error: That server isn't this window's."));
    await signInOnApi();

    await expect(actions.linkThisComputer()).resolves.toEqual({ ok: false, error: "That server isn't this window's." });
    expect(api.sent.map((r) => r.key)).toContain("DELETE /api/v1/desktops/d1");
    expect(state().desktops.items).toEqual([]);
  });

  it("unlinking this computer deletes it and the app forgets it; unlinking another one leaves the app alone", async () => {
    app.install({ state: { ...unlinkedComputer, linked: true, desktopId: "d1", connection: "online" } });
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [apiDesktop("d1", "ALI-PC"), apiDesktop("d2", "Work laptop")] } };
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    api.routes["DELETE /api/v1/desktops/d2"] = { status: 404, body: { detail: "Not found" } };
    await signInOnApi();
    await actions.loadDesktops();

    await expect(actions.unlinkDesktop("d2")).resolves.toEqual({ ok: true }); // already gone: gone here too
    expect(app.localAgents.unlink).not.toHaveBeenCalled();

    await actions.loadDesktops({ force: true });
    await expect(actions.unlinkDesktop("d1")).resolves.toEqual({ ok: true });
    expect(app.localAgents.unlink).toHaveBeenCalledTimes(1);
    expect(state().desktops.items.map((d) => d.id)).toEqual(["d2"]);
  });

  it("renaming keeps names short and saves the API's answer", async () => {
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [apiDesktop("d1", "ALI-PC")] } };
    api.routes["PATCH /api/v1/desktops/d1"] = { status: 200, body: apiDesktop("d1", "Ali's PC") };
    await signInOnApi();
    await actions.loadDesktops();

    await expect(actions.renameDesktop("d1", "   ")).resolves.toEqual({ ok: false, error: "Give this computer a name." });
    await expect(actions.renameDesktop("d1", "x".repeat(61))).resolves.toMatchObject({ ok: false });
    await expect(actions.renameDesktop("d1", " Ali's PC ")).resolves.toEqual({ ok: true });
    expect(api.sent.find((r) => r.key === "PATCH /api/v1/desktops/d1")?.body).toEqual({ name: "Ali's PC" });
    expect(state().desktops.items[0].name).toBe("Ali's PC");
  });

  it("a link code comes as one command to run on the other computer, with the computers there are already", async () => {
    api.routes["POST /api/v1/desktops/link-code"] = { status: 201, body: { code: "7Q2K-M9XT-4HBW-ZC3R", expiresAt: "2026-12-23T10:10:00Z" } };
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [apiDesktop("d1", "ALI-PC"), { ...apiDesktop("d2", "Mini PC"), alwaysOn: true }] } };
    await signInOnApi();

    await expect(actions.newLinkCode()).resolves.toEqual({
      ok: true, expiresAt: "2026-12-23T10:10:00Z", before: ["d1", "d2"], reach: "needs-https",
      command: `npx -y --allow-remote=all ${window.location.origin}/downloads/botdesk-command.tgz link 7Q2K-M9XT-4HBW-ZC3R --start --server http://api.test`,
    });
    expect(state().desktops.items.map((d) => d.alwaysOn)).toEqual([false, true]); // the first says nothing about it: an older API
    expect(JSON.stringify(state())).not.toContain("7Q2K"); // the code is only on the page that asked for it

    api.routes["POST /api/v1/desktops/link-code"] = { status: 409, body: { detail: "You can link 10 computers. Unlink one first." } };
    await expect(actions.newLinkCode()).resolves.toEqual({ ok: false, error: "You can link 10 computers. Unlink one first." });
  });

  it("signing out in the desktop app unlinks this computer first, so it stops working for you", async () => {
    app.install({ state: { ...unlinkedComputer, linked: true, desktopId: "d1", connection: "online" } });
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await signInOnApi();

    await actions.signOut();

    const keys = api.sent.map((r) => r.key);
    expect(keys.indexOf("DELETE /api/v1/desktops/d1")).toBeGreaterThan(-1);
    expect(keys.indexOf("DELETE /api/v1/desktops/d1")).toBeLessThan(keys.indexOf("POST /api/v1/auth/sign-out"));
    expect(app.localAgents.unlink).toHaveBeenCalled();
    expect(state().authStatus).toBe("signed-out");
  });

  it("a computer linked to someone else is still forgotten on sign-out, and the API's refusal doesn't stop it", async () => {
    app.install({ state: { ...unlinkedComputer, linked: true, desktopId: "theirs", connection: "online" } });
    api.routes["DELETE /api/v1/desktops/theirs"] = { status: 404, body: { detail: "Not found" } };
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await signInOnApi();

    await actions.signOut();
    expect(app.localAgents.unlink).toHaveBeenCalled();
    expect(state().authStatus).toBe("signed-out");
  });

  it("signing out in a browser, or an app with nothing linked, deletes no desktop", async () => {
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await signInOnApi();
    await actions.signOut();
    expect(api.sent.some((r) => r.key.startsWith("DELETE /api/v1/desktops"))).toBe(false);

    app.install();
    await signInOnApi();
    await actions.signOut();
    expect(api.sent.some((r) => r.key.startsWith("DELETE /api/v1/desktops"))).toBe(false);
    expect(app.localAgents.unlink).not.toHaveBeenCalled();
  });
});

describe("your desktops in the demo", () => {
  const app = useFakeDesktopApp();

  it("lists Ali's PC and the mini PC, whose ready tools are in the model list; unlinking them takes them away, and linking needs an account", async () => {
    app.install();
    expect(state().desktops.items.map((d) => [d.name, d.alwaysOn])).toEqual([["Ali's PC", false], ["Mini PC", true]]);
    expect(state().models.filter((m) => m.provider === "desktop").map((m) => m.name)).toContain("Claude Code · Sonnet");

    await expect(actions.linkThisComputer()).resolves.toMatchObject({ ok: false, error: expect.stringMatching(/needs an account/) });
    expect(app.localAgents.link).not.toHaveBeenCalled();

    await expect(actions.newLinkCode()).resolves.toMatchObject({ ok: true, sample: true });

    await actions.unlinkDesktop("dk_ali_pc");
    expect(state().models.filter((m) => m.provider === "desktop").map((m) => m.name)).not.toContain("Codex · Default");
    await actions.unlinkDesktop("dk_mini_pc");
    expect(state().desktops.items).toEqual([]);
    expect(state().models.some((m) => m.provider === "desktop")).toBe(false);
    expect(app.localAgents.unlink).not.toHaveBeenCalled();
  });
});

describe("a bot working through a tool on Ali's PC, in the demo", () => {
  it("waits for the computer, works there with the tool's status, then replies", () => {
    vi.useFakeTimers();
    actions.updateBot("b_chief", { modelId: "desktop:claude-code/sonnet" });
    actions.sendMessage("t_chief", "Tidy the notes");
    const run = () => state().runs.find((r) => r.threadId === "t_chief");

    expect(run()).toMatchObject({ status: "waiting_desktop", localTurn: { state: "queued", desktopName: "Ali's PC", agentName: "Claude Code" } });
    vi.advanceTimersByTime(1_300);
    expect(run()?.localTurn).toMatchObject({ state: "working", detail: "Reading the request" });
    expect(state().bots.find((b) => b.id === "b_chief")?.statusText).toBe("Working in Claude Code");

    vi.advanceTimersByTime(30_000);
    expect(run()).toBeUndefined();
    const reply = state().messages.filter((m) => m.threadId === "t_chief").at(-1)!;
    expect(reply).toMatchObject({ author: { type: "bot", id: "b_chief" }, status: "complete" });
  });
});

describe("the desktop app misbehaving (review fixes)", () => {
  const api = withFakeApi();
  const app = useFakeDesktopApp();
  const linkedHere = { ...unlinkedComputer, linked: true, desktopId: "d1", connection: "online" as const };

  it("sign-out finishes within 5 seconds even when the app never answers", async () => {
    app.install({ state: linkedHere });
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await signInOnApi();
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    app.localAgents.getState.mockImplementationOnce(() => new Promise(() => {}));

    const out = actions.signOut();
    await vi.advanceTimersByTimeAsync(5_000);
    await out;
    expect(state().authStatus).toBe("signed-out");
  });

  it("sign-out also finishes when the app takes the DELETE but never forgets its link", async () => {
    app.install({ state: linkedHere });
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await signInOnApi();
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    app.localAgents.unlink.mockImplementationOnce(() => new Promise(() => {}));

    const out = actions.signOut();
    await vi.advanceTimersByTimeAsync(5_000);
    await out;
    expect(state().authStatus).toBe("signed-out");
  });

  it("the lists don't catch up with this computer after you've signed out", async () => {
    app.install({ state: linkedHere });
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await signInOnApi();
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    await actions.checkLocalAgents(); // the app's tools changed: a catch-up is due in 1.5 s
    await actions.signOut();
    const sentBefore = api.sent.length;

    await vi.advanceTimersByTimeAsync(2_000);
    expect(api.sent.slice(sentBefore).map((r) => r.key)).toEqual([]);
  });

  it("when the server unlinks this computer but the app can't forget it, says so and offers Unlink here", async () => {
    app.install({ state: linkedHere });
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [apiDesktop("d1", "ALI-PC")] } };
    api.routes["DELETE /api/v1/desktops/d1"] = { status: 204 };
    await signInOnApi();
    await actions.loadDesktops();
    app.localAgents.unlink.mockRejectedValueOnce(new Error("Error invoking remote method 'local-agents:unlink': Error: The link store is locked."));

    await expect(actions.unlinkDesktop("d1")).resolves.toEqual({ ok: false, error: "This computer couldn't forget its link: The link store is locked." });
    expect(state().desktops.items).toEqual([]);

    await expect(actions.forgetThisComputer()).resolves.toEqual({ ok: true });
    expect(app.localAgents.unlink).toHaveBeenCalledTimes(2);
  });
});
