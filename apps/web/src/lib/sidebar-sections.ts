/*
 * Which sidebar sections (Pinned, Bots, Groups, Workspace) you folded, like VS Code's side bar.
 * A per-browser convenience: kept in localStorage, and everything still works when storage is
 * blocked (private windows) — sections then simply start open.
 */

const KEY = "botdesk.sidebar.folded";
const listeners = new Set<() => void>();
let folded: ReadonlySet<string> | null = null;

function read(): ReadonlySet<string> {
  if (folded) return folded;
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    folded = new Set(Array.isArray(saved) ? saved.filter((id): id is string => typeof id === "string") : []);
  } catch {
    folded = new Set();
  }
  return folded;
}

export function isSectionFolded(id: string): boolean {
  return read().has(id);
}

export function setSectionFolded(id: string, fold: boolean): void {
  const next = new Set(read());
  if (fold) next.add(id);
  else next.delete(id);
  folded = next;
  try {
    localStorage.setItem(KEY, JSON.stringify([...next]));
  } catch {
    // Storage blocked: the choice lasts until the page reloads.
  }
  listeners.forEach((listener) => listener());
}

export function subscribeToSections(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** For tests: forget what was read, so the next read comes from storage again. */
export function resetSectionsForTests(): void {
  folded = null;
}
