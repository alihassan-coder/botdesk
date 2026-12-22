import { describe, expect, it } from "vitest";
import { templateNeeds, type TemplateSurroundings } from "./template-needs";

const around = (patch: Partial<TemplateSurroundings> = {}): TemplateSurroundings => ({
  connectedApps: new Set(), connectableApps: new Set(["gmail"]), hasModel: true, ...patch,
});
const inbox = { plugins: ["gmail"], needsLocalAgent: false };
const chief = { plugins: [], needsLocalAgent: false };
const coder = { plugins: [], needsLocalAgent: true };

describe("what a marketplace bot needs before it can work", () => {
  it("nothing, when it has all it works with", () => {
    expect(templateNeeds(chief, around())).toEqual({ kind: "ready" });
    expect(templateNeeds(inbox, around({ connectedApps: new Set(["gmail"]) }))).toEqual({ kind: "ready" });
  });

  it("its app, and whether you can connect that here", () => {
    expect(templateNeeds(inbox, around())).toEqual({ kind: "app", app: "gmail", canConnect: true });
    expect(templateNeeds(inbox, around({ connectableApps: new Set() }))).toEqual({ kind: "app", app: "gmail", canConnect: false });
  });

  it("an AI model before anything else", () => {
    expect(templateNeeds(inbox, around({ hasModel: false }))).toEqual({ kind: "model" });
  });

  it("a coding tool on your computer instead of an AI key", () => {
    expect(templateNeeds(coder, around({ hasModel: false }))).toEqual({ kind: "local-agent" });
    expect(templateNeeds(coder, around({ hasModel: false, localAgent: "Claude Code" }))).toEqual({ kind: "ready", with: "Claude Code" });
  });
});
