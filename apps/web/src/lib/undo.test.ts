import { describe, expect, it } from "vitest";
import type { Undoable, UndoAnswer } from "@/data/types";
import { afterUndo, isAllUndone, undoToast } from "./undo";

const ALI = { id: "u_me", name: "Ali" };
const AT = "2026-12-23T11:40:00Z";
const answer = (states: Record<string, UndoAnswer["results"][number]["state"]>, detail: string | null = null): UndoAnswer => ({
  by: ALI, at: AT, results: Object.entries(states).map(([actionId, state]) => ({ actionId, state, detail })),
});
const row = (...actionIds: string[]): Undoable => ({ undo: { actionIds } });

describe("afterUndo", () => {
  it("is undone by whom and when, and offers nothing more", () => {
    expect(afterUndo(row("a", "b"), answer({ a: "undone", b: "undone" }))).toEqual({ undo: null, undone: { count: 2, by: ALI, at: AT, detail: null } });
  });

  it("says how many stay because they changed since, and doesn't offer those again", () => {
    expect(afterUndo(row("a", "b", "c"), answer({ a: "undone", b: "kept", c: "undone" }))).toEqual({
      undo: null, undone: { count: 2, by: ALI, at: AT, detail: "1 of 3 stays: it changed since." },
    });
  });

  it("keeps offering what couldn't be reached", () => {
    expect(afterUndo({ undo: { actionIds: ["a", "b"], removes: ["b.md"] } }, answer({ a: "undone", b: "failed" }))).toEqual({ undo: { actionIds: ["b"], removes: ["b.md"] }, undone: { count: 1, by: ALI, at: AT, detail: null } });
    const untouched = row("a");
    expect(afterUndo(untouched, { ...answer({ a: "failed" }), by: null, at: null })).toBe(untouched);
  });

  it("adds to what was undone before", () => {
    const partly: Undoable = { undo: { actionIds: ["b"] }, undone: { count: 1, by: ALI, at: "2026-12-23T11:00:00Z", detail: null } };
    expect(afterUndo(partly, answer({ b: "undone" })).undone).toEqual({ count: 2, by: ALI, at: AT, detail: null });
  });

  it("says in the server's words why a single one stays", () => {
    expect(afterUndo(row("a"), answer({ a: "kept" }, "This draft was edited since, so it stays."))).toEqual({
      undo: null, undone: { count: 0, by: ALI, at: AT, detail: "This draft was edited since, so it stays." },
    });
  });

  it("leaves other rows as they are, the same object", () => {
    const other = row("x");
    expect(afterUndo(other, answer({ a: "undone" }))).toBe(other);
    const plain = {};
    expect(afterUndo(plain, answer({ a: "undone" }))).toBe(plain);
  });
});

it("isAllUndone only when nothing of the row stands any more", () => {
  const undone = (count: number) => ({ count, by: ALI, at: AT, detail: null });
  expect([isAllUndone({ undone: undone(2) }, 2), isAllUndone({ undone: undone(1) }, 2), isAllUndone({ undone: undone(0) }, 1), isAllUndone({}, 1)]).toEqual([true, false, false, false]);
});

describe("undoToast", () => {
  it.each([
    [{ a: "undone" }, { ok: true, text: "Undone" }],
    [{ a: "undone", b: "undone" }, { ok: true, text: "Undid 2" }],
    [{ a: "undone", b: "kept", c: "kept" }, { ok: true, text: "Undid 1. 2 stay: they changed since." }],
    [{ a: "kept", b: "kept" }, { ok: false, text: "Nothing undone: they changed since." }],
    [{ a: "undone", b: "failed" }, { ok: false, text: "Undid 1. 1 couldn't be undone. Try again." }],
  ] as const)("%o", (states, said) => {
    expect(undoToast(answer(states))).toEqual(said);
  });

  it("says the reason when all that failed had the same", () => {
    const later = "The bot changed this again after that. Undo that first.";
    expect(undoToast(answer({ a: "failed", b: "failed" }, later))).toEqual({ ok: false, text: `Nothing undone. ${later}` });
  });

  it("says why when it's only one", () => {
    expect(undoToast(answer({ a: "kept" }, "This draft was edited since, so it stays."))).toEqual({ ok: false, text: "This draft was edited since, so it stays." });
    expect(undoToast(answer({ a: "failed" }, "Gmail didn't answer."))).toEqual({ ok: false, text: "Gmail didn't answer." });
  });
});
