import { expect, test } from "@playwright/test";
import {
  FakeUpdater,
  initialUpdateState,
  installOrUndo,
  menuCheckMessage,
  nextUpdateState,
  releaseNotesText,
  RELEASES,
  Updates,
  type UpdateEvent,
  type UpdateState,
} from "../src/updates";

const NOW = new Date("2026-12-18T10:00:00.000Z");
const idle = initialUpdateState("0.2.0", true);
const notes = "<h2>What's new</h2><ul><li>Local agents</li><li>Update notices &amp; more</li></ul>";
const info = { version: "0.3.0", releaseNotes: notes };
const URL_030 = "https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.3.0";

const at = (fields: Partial<UpdateState>): UpdateState => ({ ...idle, ...fields });

test("starts idle in the installed app, and unsupported while developing", () => {
  expect(idle).toEqual({ currentVersion: "0.2.0", status: "idle", version: null, releaseNotes: null, releaseUrl: null, percent: null, checkedAt: null, error: null });
  expect(initialUpdateState("0.2.0", false).status).toBe("unsupported");
});

test("each event from the updater moves the state", () => {
  const cases: { what: string; from: UpdateState; event: UpdateEvent; to: Partial<UpdateState> }[] = [
    { what: "a check starts", from: idle, event: { type: "checking-for-update" }, to: { status: "checking" } },
    { what: "a check after a failed one clears the error", from: at({ status: "error", error: "x" }), event: { type: "checking-for-update" }, to: { status: "checking", error: null } },
    {
      what: "nothing newer",
      from: at({ status: "checking" }),
      event: { type: "update-not-available", info: { version: "0.2.0" } },
      to: { status: "up-to-date", version: null, checkedAt: NOW.toISOString() },
    },
    {
      what: "a newer version",
      from: at({ status: "checking" }),
      event: { type: "update-available", info },
      to: { status: "available", version: "0.3.0", releaseNotes: "What's new\n\n• Local agents\n• Update notices & more", releaseUrl: URL_030, checkedAt: NOW.toISOString() },
    },
    { what: "downloading", from: at({ status: "available", version: "0.3.0" }), event: { type: "download-progress", percent: 41.7 }, to: { status: "downloading", version: "0.3.0", percent: 41 } },
    { what: "progress stays within 0 to 100", from: at({ status: "downloading" }), event: { type: "download-progress", percent: 140 }, to: { percent: 100 } },
    { what: "progress that isn't a number reads as 0", from: at({ status: "downloading" }), event: { type: "download-progress", percent: Number.NaN }, to: { percent: 0 } },
    {
      what: "downloaded",
      from: at({ status: "downloading", version: "0.3.0", percent: 99 }),
      event: { type: "update-downloaded", info },
      to: { status: "ready", version: "0.3.0", percent: null, releaseUrl: URL_030, releaseNotes: "What's new\n\n• Local agents\n• Update notices & more" },
    },
    { what: "a check can't fail a downloaded update", from: at({ status: "ready", version: "0.3.0" }), event: { type: "error", message: "net::ERR_INTERNET_DISCONNECTED" }, to: { status: "ready", error: null } },
    { what: "a later check keeps a downloaded update", from: at({ status: "ready", version: "0.3.0" }), event: { type: "checking-for-update" }, to: { status: "ready" } },
    { what: "a check while downloading keeps downloading", from: at({ status: "downloading", percent: 30 }), event: { type: "checking-for-update" }, to: { status: "downloading", percent: 30 } },
    { what: "late progress after the download doesn't undo it", from: at({ status: "ready", version: "0.3.0" }), event: { type: "download-progress", percent: 100 }, to: { status: "ready", percent: null } },
    {
      what: "no network while checking",
      from: at({ status: "checking" }),
      event: { type: "error", message: "net::ERR_INTERNET_DISCONNECTED" },
      to: { status: "error", error: "Couldn't reach the update server. Check the internet connection.", checkedAt: NOW.toISOString() },
    },
    {
      what: "no release published yet",
      from: at({ status: "checking" }),
      event: { type: "error", message: "HttpError: 404 Not Found ... Cannot find latest.yml in the latest release artifacts" },
      to: { status: "error", error: "No update has been published for this app yet.", checkedAt: NOW.toISOString() },
    },
    {
      what: "a download that fails",
      from: at({ status: "downloading", version: "0.3.0", percent: 12 }),
      event: { type: "error", message: "socket hang up" },
      to: { status: "error", percent: null, version: "0.3.0", error: "The update couldn't be downloaded. BotDesk will try again later." },
    },
    {
      what: "a signature that doesn't match",
      from: at({ status: "downloading", version: "0.3.0" }),
      event: { type: "error", message: "New version 0.3.0 is not signed by the application owner: publisherNames: x" },
      to: { status: "error", error: "The update couldn't be verified, so it wasn't installed." },
    },
    { what: "an unknown error", from: at({ status: "checking" }), event: { type: "error", message: "Something odd at C:\\Users\\x" }, to: { status: "error", error: "Couldn't check for updates.", checkedAt: NOW.toISOString() } },
    { what: "a version that isn't one gets no link", from: at({ status: "checking" }), event: { type: "update-available", info: { version: "../../evil" } }, to: { status: "available", version: null, releaseUrl: null, checkedAt: NOW.toISOString() } },
    { what: "events while developing are ignored", from: initialUpdateState("0.2.0", false), event: { type: "checking-for-update" }, to: { status: "unsupported" } },
  ];
  for (const c of cases) expect(nextUpdateState(c.from, c.event, NOW), c.what).toEqual({ ...c.from, ...c.to });
});

test("release notes become plain text of at most 4000 characters", () => {
  expect(releaseNotesText("<p>Fixes &lt;b&gt; tags.<br>Second&nbsp;line &#8212; &#x2713;</p><script>alert(1)</script>")).toBe("Fixes <b> tags.\nSecond line — ✓");
  expect(releaseNotesText([{ version: "0.3.0", note: "<p>New</p>" }, { version: "0.2.1", note: null }])).toBe("0.3.0\nNew");
  expect(releaseNotesText(null)).toBeNull();
  expect(releaseNotesText("   ")).toBeNull();
  const long = releaseNotesText("a".repeat(5000))!;
  expect(long.length).toBe(4000);
  expect(long.endsWith("…")).toBe(true);
});

test("the release links match where electron-builder publishes", () => {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const config = require("../electron-builder.config.cjs") as { publish: { owner: string; repo: string; tagNamePrefix: string }[] };
  expect(RELEASES).toEqual({ owner: config.publish[0].owner, repo: config.publish[0].repo, tagNamePrefix: config.publish[0].tagNamePrefix });
});

test("the menu's check says what happened", () => {
  expect(menuCheckMessage(at({ status: "up-to-date" }))).toEqual({ message: "BotDesk is up to date.", detail: "Version 0.2.0 is the newest version.", restart: false });
  expect(menuCheckMessage(at({ status: "downloading", version: "0.3.0", percent: 40 }))).toMatchObject({ message: "BotDesk 0.3.0 is downloading (40%).", restart: false });
  expect(menuCheckMessage(at({ status: "ready", version: "0.3.0", releaseNotes: "New things" }))).toEqual({ message: "BotDesk 0.3.0 is ready to install.", detail: "New things\n\nRestart BotDesk to finish updating.", restart: true });
  expect(menuCheckMessage(at({ status: "error", error: "Couldn't check for updates." }))).toMatchObject({ message: "Couldn't check for updates.", restart: false });
  expect(menuCheckMessage(initialUpdateState("0.2.0", false))).toMatchObject({ message: "Updates work in the installed app only.", restart: false });
});

test("Updates: check, changes to listeners, and install only once ready", async () => {
  const sent: UpdateEvent[] = [];
  let installs = 0;
  const updates = new Updates({
    currentVersion: "0.2.0",
    supported: true,
    updater: { check: async () => void sent.push({ type: "checking-for-update" }), install: () => void installs++ },
    now: () => NOW,
  });
  const seen: string[] = [];
  const off = updates.onChange((state) => seen.push(state.status));
  updates.handle({ type: "checking-for-update" });
  updates.handle({ type: "update-available", info });
  await updates.install();
  expect(installs).toBe(0); // not downloaded yet
  updates.handle({ type: "update-downloaded", info });
  await updates.install();
  expect(installs).toBe(1);
  off();
  updates.handle({ type: "update-not-available", info });
  expect(seen).toEqual(["checking", "available", "ready"]);
  expect((await updates.check()).status).toBe("ready");
  expect(sent).toHaveLength(1);
});

test("Updates: a check that throws becomes an error state, and while developing nothing is checked", async () => {
  const failing = new Updates({ currentVersion: "0.2.0", supported: true, updater: { check: () => Promise.reject(new Error("net::ERR_NAME_NOT_RESOLVED")), install: () => undefined }, now: () => NOW });
  expect(await failing.check()).toMatchObject({ status: "error", error: "Couldn't reach the update server. Check the internet connection." });
  let checks = 0;
  const dev = new Updates({ currentVersion: "0.2.0", supported: false, updater: { check: async () => void checks++, install: () => undefined }, now: () => NOW });
  expect((await dev.check()).status).toBe("unsupported");
  expect(checks).toBe(0);
});

test("the fake update: available, downloading with rising percent, then ready with notes", async () => {
  const events: UpdateEvent[] = [];
  const fake = new FakeUpdater("0.2.0", (event) => events.push(event), { stepMs: 5, steps: 6 });
  await fake.check();
  await expect.poll(() => events.at(-1)?.type).toBe("update-downloaded");
  expect(events.map((e) => e.type)).toEqual([
    "checking-for-update",
    "update-available",
    "download-progress",
    "download-progress",
    "download-progress",
    "download-progress",
    "download-progress",
    "download-progress",
    "update-downloaded",
  ]);
  const percents = events.flatMap((e) => (e.type === "download-progress" ? [e.percent] : []));
  expect(percents).toEqual([...percents].sort((a, b) => a - b));
  expect(percents.at(-1)).toBe(100);
  const ready = events.reduce((state, event) => nextUpdateState(state, event, NOW), initialUpdateState("0.2.0", true));
  expect(ready).toMatchObject({ status: "ready", version: "0.2.1", releaseUrl: "https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.2.1" });
  expect(ready.releaseNotes).toContain("This is a pretend update");
  // A second check while one runs doesn't start another.
  await Promise.all([fake.check(), fake.check()]);
  await expect.poll(() => events.filter((e) => e.type === "update-downloaded").length).toBe(2);
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(events.filter((e) => e.type === "checking-for-update")).toHaveLength(2);
});

test.describe("installing: the app gets ready to quit, and is put back if the installer doesn't take over", () => {
  function steps(fields: { start?: () => void; quitBegins?: boolean }) {
    const log: string[] = [];
    return {
      log,
      steps: {
        prepare: async () => void log.push("prepare"),
        start: () => {
          log.push("start");
          fields.start?.();
        },
        quitBegins: async (waitMs: number) => {
          log.push(`wait ${waitMs}`);
          return fields.quitBegins ?? true;
        },
        undo: () => void log.push("undo"),
      },
    };
  }

  test("the quit begins: nothing is undone", async () => {
    const { log, steps: s } = steps({});
    await installOrUndo(s, 50);
    expect(log).toEqual(["prepare", "wait 50", "start"]);
  });

  test("the quit never begins: undone, and the page hears why", async () => {
    const { log, steps: s } = steps({ quitBegins: false });
    await expect(installOrUndo(s, 50)).rejects.toThrow("The update couldn't be installed now. BotDesk will try again the next time it quits.");
    expect(log).toEqual(["prepare", "wait 50", "start", "undo"]);
  });

  test("starting the installer throws: undone", async () => {
    const { log, steps: s } = steps({ start: () => { throw new Error("EACCES C:\\x"); }, quitBegins: false });
    await expect(installOrUndo(s, 50)).rejects.toThrow("The update couldn't be installed now.");
    expect(log).toEqual(["prepare", "wait 50", "start", "undo"]);
  });

  test("Updates.install passes the failure on", async () => {
    const updates = new Updates({ currentVersion: "0.2.0", supported: true, updater: { check: async () => undefined, install: () => Promise.reject(new Error("The update couldn't be installed now.")) }, now: () => NOW });
    updates.handle({ type: "update-downloaded", info });
    await expect(updates.install()).rejects.toThrow("The update couldn't be installed now.");
    expect(updates.state().status).toBe("ready");
  });
});
