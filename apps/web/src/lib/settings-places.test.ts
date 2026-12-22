import { existsSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import nextConfig from "../../next.config";
import { SETTINGS_PLACES, placeOf } from "./settings-places";

// Vitest runs from apps/web.
const hasPage = (href: string) => existsSync(join(process.cwd(), "src/app/(app)", href, "page.tsx"));
const pages = SETTINGS_PLACES.flatMap((place) => place.pages);

describe("Settings' places", () => {
  it("every link has its page, once", () => {
    expect(pages.filter((page) => !hasPage(page.href))).toEqual([]);
    expect(new Set(pages.map((page) => page.href)).size).toBe(pages.length);
  });

  it("every address Settings ever had still leads somewhere", async () => {
    const old = ["profile", "organization", "appearance", "models", "local-agents", "computers", "security", "members", "usage", "memory"].map((s) => `/settings/${s}`);
    const redirects = (await nextConfig.redirects!()) as { source: string; destination: string }[];
    const moved = new Map(redirects.map((r) => [r.source, r.destination]));
    for (const address of old) expect(placeOf(moved.get(address) ?? address), address).toBeDefined();
  });
});
