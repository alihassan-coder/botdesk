import { describe, expect, it } from "vitest";
import { linkCommand, minutesLeft, PUBLIC_SERVER, reachableFrom } from "./always-on";

const CODE = "7Q2K-M9XT-4HBW-ZC3R";

describe("the command that links a computer", () => {
  it("is one line, and names the server only when it isn't the public one", () => {
    expect(linkCommand({ code: CODE, web: PUBLIC_SERVER, api: PUBLIC_SERVER })).toBe(
      `npx -y --allow-remote=all https://botdesk-team.vercel.app/downloads/botdesk-command.tgz link ${CODE} --start`,
    );
    expect(linkCommand({ code: CODE, web: "https://bots.example.com", api: "https://api.example.com" })).toBe(
      `npx -y --allow-remote=all https://bots.example.com/downloads/botdesk-command.tgz link ${CODE} --start --server https://api.example.com`,
    );
  });

  it("can't reach a BotDesk on this computer from another one, nor one without https", () => {
    expect(reachableFrom("https://bots.example.com")).toBe("anywhere");
    expect(reachableFrom("http://192.168.1.20:8000")).toBe("needs-https");
    expect(reachableFrom("http://localhost:8000")).toBe("here-only");
  });
});

describe("how long a code works", () => {
  it("counts whole minutes down, says 1 to the end, and then nothing", () => {
    const now = Date.parse("2026-12-23T10:00:00Z");
    const after = (seconds: number) => minutesLeft(new Date(now + seconds * 1000).toISOString(), now);
    expect([600, 599, 61, 20, 0, -5].map(after)).toEqual([10, 9, 1, 1, null, null]);
  });
});
