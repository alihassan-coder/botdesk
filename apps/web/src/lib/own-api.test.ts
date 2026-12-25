import { describe, expect, it } from "vitest";
import type { OwnApi } from "@/data/types";
import { docsLine, formOf, inputOf, isMissing, keepsKey } from "./own-api";

const shop: OwnApi = {
  id: "a1", pluginId: "api-1a2b3c4d", name: "Shop", address: "https://api.acme.dev/v1", about: "", keyKind: "header", keyName: "X-Key",
  docsUrl: null, docsKind: "none", docsProblem: null, operationCount: 0, operationsLeftOut: 0,
};
const fresh = { ...formOf(null), name: " Shop ", address: " https://api.acme.dev " };

describe("connecting an app by its API", () => {
  it("sends only what this kind of key needs", () => {
    expect(inputOf({ ...fresh, keyName: "left over", key: " test-key-not-real-1234 " })).toEqual({
      name: "Shop", address: "https://api.acme.dev", about: "", keyKind: "bearer", key: "test-key-not-real-1234",
    });
    expect(inputOf({ ...fresh, keyKind: "query", keyName: "api_key", key: "k" })).toMatchObject({ keyKind: "query", keyName: "api_key", key: "k" });
    expect(inputOf({ ...fresh, keyKind: "none", key: "left over" })).not.toHaveProperty("key");
  });

  it("knows what is still missing", () => {
    expect(isMissing(fresh, null)).toBe(true); // no key yet
    expect(isMissing({ ...fresh, key: "k" }, null)).toBe(false);
    expect(isMissing({ ...fresh, keyKind: "header", key: "k" }, null)).toBe(true); // which header?
    expect(isMissing({ ...fresh, keyKind: "none" }, null)).toBe(false);
    expect(isMissing({ ...fresh, keyKind: "basic", keyName: "only-a-user-name" }, null)).toBe(false);
  });

  it("keeps the saved key while the app stays in its place, and asks for it again elsewhere", () => {
    const edit = formOf(shop);
    expect(edit.key).toBe("");
    expect(keepsKey({ ...edit, address: "https://api.acme.dev/v2" }, shop)).toBe(true);
    expect(isMissing(edit, shop)).toBe(false);
    for (const address of ["https://api.acme.dev:8443/v1", "https://evil.example/v1", "not an address"]) {
      expect(keepsKey({ ...edit, address }, shop)).toBe(false);
      expect(isMissing({ ...edit, address }, shop)).toBe(true);
    }
  });

  it("says what bots know about it", () => {
    expect(docsLine({ ...shop, docsKind: "description", operationCount: 1 })).toBe("Bots can look up 1 thing it can do");
    expect(docsLine({ ...shop, docsKind: "description", operationCount: 1500, operationsLeftOut: 200 })).toBe("Bots can look up 1500 things it can do, 200 more left out");
    expect(docsLine(shop)).toBe("No documentation found");
  });
});
