import type { Undoable, UndoAnswer } from "@/data/types";

/** How one thing a bot did (or a row of alike ones) stands after an undo (ADR 0051). The same object when it wasn't about this one. */
export function afterUndo<T extends Undoable>(thing: T, { results, by, at }: UndoAnswer): T {
  const offered = thing.undo?.actionIds ?? [];
  const mine = results.filter((result) => offered.includes(result.actionId) && result.state !== "failed");
  if (mine.length === 0 || !by || !at) return thing;
  const kept = mine.filter((result) => result.state === "kept");
  const before = thing.undone?.count ?? 0;
  const all = offered.length + before;
  const left = offered.filter((id) => !mine.some((result) => result.actionId === id));
  return {
    ...thing,
    undo: left.length > 0 ? { ...thing.undo, actionIds: left } : null,
    undone: { count: before + mine.length - kept.length, by, at, detail: whyKept(kept, all) ?? thing.undone?.detail ?? null },
  };
}

function whyKept(kept: UndoAnswer["results"], all: number): string | null {
  if (kept.length === 0) return null;
  if (all === 1) return kept[0].detail ?? "It changed since, so it stays.";
  return `${kept.length} of ${all} ${kept.length === 1 ? "stays: it" : "stay: they"} changed since.`;
}

/** Whether nothing of it stands any more. */
export const isAllUndone = ({ undone }: Undoable, count: number) => (undone?.count ?? 0) >= count;

/** What the person who clicked reads. */
export function undoToast({ results }: UndoAnswer): { ok: boolean; text: string } {
  const count = (state: UndoAnswer["results"][number]["state"]) => results.filter((result) => result.state === state).length;
  const undone = count("undone"), kept = count("kept"), failed = count("failed");
  if (results.length === 1) return { ok: undone === 1, text: undone ? "Undone" : results[0].detail ?? (kept ? "It changed since, so it stays." : "That couldn't be reached. Try again.") };
  if (undone === 0 && failed === 0) return { ok: false, text: "Nothing undone: they changed since." };
  // One reason for all that failed says it better than a count: "The bot changed this again after that. Undo that first."
  const reasons = new Set(results.flatMap((result) => (result.state === "failed" ? [result.detail] : [])));
  const reason = reasons.size === 1 ? [...reasons][0] : null;
  const said = [
    undone > 0 ? `Undid ${undone}` : "Nothing undone",
    ...(kept > 0 ? [kept === 1 ? "1 stays: it changed since" : `${kept} stay: they changed since`] : []),
    ...(failed > 0 ? (reason ? [reason.replace(/\.$/, "")] : [`${failed} couldn't be undone`, "Try again"]) : []),
  ];
  return { ok: failed === 0, text: said.length === 1 ? said[0] : `${said.join(". ")}.` };
}
