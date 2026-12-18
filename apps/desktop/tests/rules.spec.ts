import { expect, test } from "@playwright/test";
import { isSameOrigin, isWebLink, parseNotice, parseServerAddress, parseWaitingCount, trayTooltip, trustedOrigin } from "../src/rules";

const SERVER = "https://botdesk.example.com";

test.describe("server addresses", () => {
  test("https addresses are kept as their origin; a missing scheme means https", () => {
    expect(parseServerAddress("https://botdesk.example.com/home?x=1")).toEqual({ ok: true, origin: SERVER });
    expect(parseServerAddress("  botdesk.example.com  ")).toEqual({ ok: true, origin: SERVER });
    expect(parseServerAddress("https://botdesk.example.com:8443")).toEqual({ ok: true, origin: "https://botdesk.example.com:8443" });
  });

  test("plain http only for this computer", () => {
    expect(parseServerAddress("http://localhost:3000")).toEqual({ ok: true, origin: "http://localhost:3000" });
    expect(parseServerAddress("http://127.0.0.1:3000/x")).toEqual({ ok: true, origin: "http://127.0.0.1:3000" });
    expect(parseServerAddress("http://botdesk.example.com").ok).toBe(false);
    expect(parseServerAddress("http://localhost.evil.com").ok).toBe(false);
  });

  test("other schemes, empty input, garbage and passwords are refused", () => {
    for (const bad of ["", "   ", "file:///C:/", "javascript:alert(1)", "ftp://botdesk.example.com", "https://", "https://user:pw@botdesk.example.com"]) {
      expect(parseServerAddress(bad).ok, bad).toBe(false);
    }
  });

  test("same origin means same scheme, host and port", () => {
    expect(isSameOrigin(`${SERVER}/approvals`, SERVER)).toBe(true);
    expect(isSameOrigin("https://botdesk.example.com.evil.com/", SERVER)).toBe(false);
    expect(isSameOrigin("http://botdesk.example.com/", SERVER)).toBe(false);
    expect(isSameOrigin("not a url", SERVER)).toBe(false);
  });

  test("only web links may open in the normal browser", () => {
    expect(isWebLink("https://mail.google.com/")).toBe(true);
    expect(isWebLink("http://example.com/")).toBe(true);
    for (const bad of ["file:///C:/Windows/System32/calc.exe", "smb://server/share", "ms-settings:privacy", "javascript:alert(1)"]) {
      expect(isWebLink(bad), bad).toBe(false);
    }
  });
});

test.describe("what the page may send over the bridge", () => {
  const notice = { title: "Approval needed", body: "Inbox Zero: Send reply to Vicky", path: "/approvals" };

  test("a well-formed notification passes", () => {
    expect(parseNotice(notice, SERVER)).toEqual(notice);
  });

  test("paths must stay on the server", () => {
    for (const path of ["//evil.com/x", "/\\evil.com", "https://evil.com/", "approvals", "/a\nb", ""]) {
      expect(parseNotice({ ...notice, path }, SERVER), JSON.stringify(path)).toBeNull();
    }
  });

  test("wrong types, empty titles and long text are refused", () => {
    expect(parseNotice(null, SERVER)).toBeNull();
    expect(parseNotice("hi", SERVER)).toBeNull();
    expect(parseNotice({ ...notice, title: 42 }, SERVER)).toBeNull();
    expect(parseNotice({ ...notice, title: "  " }, SERVER)).toBeNull();
    expect(parseNotice({ ...notice, title: "x".repeat(121) }, SERVER)).toBeNull();
    expect(parseNotice({ ...notice, body: "x".repeat(401) }, SERVER)).toBeNull();
  });

  test("the waiting count is a whole number from 0 to 999", () => {
    expect(parseWaitingCount(0)).toBe(0);
    expect(parseWaitingCount(999)).toBe(999);
    for (const bad of [-1, 1000, 1.5, NaN, Infinity, "3", null, undefined]) expect(parseWaitingCount(bad), String(bad)).toBeNull();
  });

  test("the tray tooltip says how many approvals wait", () => {
    expect(trayTooltip(0)).toBe("BotDesk");
    expect(trayTooltip(1)).toBe("BotDesk · 1 approval waiting");
    expect(trayTooltip(4)).toBe("BotDesk · 4 approvals waiting");
  });
});

test.describe("who may use the bridge", () => {
  const mainFrame = { url: `${SERVER}/settings/local-agents` };
  const webContents = { mainFrame };
  const win = { isDestroyed: () => false, webContents };

  test("the main window's top page, on the server", () => {
    expect(trustedOrigin({ sender: webContents, senderFrame: mainFrame }, win, SERVER)).toBe(SERVER);
  });

  test("not a frame inside the page, another window, another site, the offline page, or a closed window", () => {
    const cases = [
      { what: "a frame inside the page", event: { sender: webContents, senderFrame: { url: `${SERVER}/embed` } }, win },
      { what: "another window", event: { sender: { mainFrame }, senderFrame: mainFrame }, win },
      { what: "a closed window", event: { sender: webContents, senderFrame: mainFrame }, win: { ...win, isDestroyed: () => true } },
      { what: "no frame", event: { sender: webContents, senderFrame: null }, win },
      { what: "no window", event: { sender: webContents, senderFrame: mainFrame }, win: null },
    ];
    for (const c of cases) expect(trustedOrigin(c.event, c.win, SERVER), c.what).toBeNull();
    // The main window's own top page, but not on the server: another site, or the offline page (a file).
    for (const url of ["https://evil.example.com/", "https://botdesk.example.com.evil.com/", "file:///C:/app/dist/static/offline.html"]) {
      const top = { url };
      const contents = { mainFrame: top };
      expect(trustedOrigin({ sender: contents, senderFrame: top }, { isDestroyed: () => false, webContents: contents }, SERVER), url).toBeNull();
    }
    expect(trustedOrigin({ sender: webContents, senderFrame: mainFrame }, win, null)).toBeNull();
  });
});
