import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { templates } from "./fixtures";

/*
 * One catalogue: the API serves `apps/api/src/templates/catalogue.json`, and the demo shows the
 * same templates, as the API lists them. The web can't import the API's file at run time (its Docker
 * image has only apps/web), so this test keeps the copy word for word.
 */
// Vitest runs from apps/web.
const catalogue: { plugins: string[] }[] = JSON.parse(readFileSync(join(process.cwd(), "../api/src/templates/catalogue.json"), "utf-8"));

describe("the demo's marketplace", () => {
  it("is the API's catalogue", () => {
    // BotDesk's own tools ("platform") aren't an app to connect, so the API's list doesn't name them.
    const listed = catalogue.map((t) => ({ ...t, plugins: t.plugins.filter((id) => id !== "platform") }));
    expect(templates).toEqual(listed);
  });

  it("has Chief, with its chief-of-staff instructions", () => {
    const chief = templates.find((t) => t.id === "chief");
    expect(chief?.instructions).toMatch(/chief of staff.*team\.handoff/);
  });
});
