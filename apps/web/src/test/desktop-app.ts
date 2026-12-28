import { act } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import type { AppUpdate, LocalAgent, LocalAgentsState } from "@/data/types";

/*
 * A fake desktop app (apps/desktop's `window.botdesk`) for tests: the bridge with `localAgents` and
 * `updates` (0.2+), or only the 0.1.0 parts with `{ old: true }`. `emit` and `emitUpdate` play the
 * app telling the page something changed. Call `useFakeDesktopApp()` at the top of a file or describe.
 */

export const claudeCode: LocalAgent = {
  id: "claude-code", name: "Claude Code", version: "2.1.347", status: "ready", detail: "Signed in with your Claude plan",
  signInCommand: "claude", usesApiKey: false, models: [{ id: "default", name: "Default" }, { id: "sonnet", name: "Sonnet" }],
};

export const codex: LocalAgent = {
  id: "codex", name: "Codex", version: "0.98.0", status: "signed_out", detail: null, signInCommand: "codex login", usesApiKey: false, models: [],
};

export const opencode: LocalAgent = {
  id: "opencode", name: "OpenCode", version: null, status: "not_installed", detail: null, signInCommand: "opencode auth login", usesApiKey: false, models: [],
};

export const antigravity: LocalAgent = {
  id: "antigravity", name: "Antigravity", version: "1.0.3", status: "error", detail: "It didn't answer in 15 seconds.", signInCommand: "agy",
  usesApiKey: false, models: [],
};

export const unlinkedComputer: LocalAgentsState = {
  computerName: "ALI-PC", platform: "win32", appVersion: "0.2.0", linked: false, desktopId: null, connection: "off",
  folder: "C:\\Users\\ali\\BotDesk", detecting: false, agents: [claudeCode, codex, opencode, antigravity], activeTurns: [], secureStorage: true, browserKept: false, asksOn: [],
};

export const idleUpdate: AppUpdate = {
  currentVersion: "0.2.0", status: "idle", version: null, releaseNotes: null, releaseUrl: null, percent: null, checkedAt: null, error: null,
};

export interface FakeDesktopApp {
  install(options?: { state?: LocalAgentsState; update?: AppUpdate; old?: boolean }): void;
  /** The app says this computer changed. */
  emit(state: LocalAgentsState): void;
  emitUpdate(update: AppUpdate): void;
  readonly localAgents: {
    getState: ReturnType<typeof vi.fn>; detect: ReturnType<typeof vi.fn>; link: ReturnType<typeof vi.fn>; unlink: ReturnType<typeof vi.fn>;
    chooseFolder: ReturnType<typeof vi.fn>; openFolder: ReturnType<typeof vi.fn>; forgetSites: ReturnType<typeof vi.fn>; stopAsking: ReturnType<typeof vi.fn>; onChange: ReturnType<typeof vi.fn>;
  };
  readonly updates: { getState: ReturnType<typeof vi.fn>; check: ReturnType<typeof vi.fn>; install: ReturnType<typeof vi.fn>; onChange: ReturnType<typeof vi.fn> };
}

export function useFakeDesktopApp(): FakeDesktopApp {
  let state = unlinkedComputer;
  let update = idleUpdate;
  const stateListeners = new Set<(s: LocalAgentsState) => void>();
  const updateListeners = new Set<(u: AppUpdate) => void>();

  const localAgents = {
    getState: vi.fn(async () => state),
    detect: vi.fn(async () => state),
    link: vi.fn(async ({ desktopId }: { desktopId: string }) => (state = { ...state, linked: true, desktopId, connection: "connecting" })),
    unlink: vi.fn(async () => (state = { ...state, linked: false, desktopId: null, connection: "off" })),
    chooseFolder: vi.fn(async () => state),
    openFolder: vi.fn(async () => {}),
    forgetSites: vi.fn(async () => (state = { ...state, browserKept: false, asksOn: [] })),
    stopAsking: vi.fn(async (site: string) => (state = { ...state, asksOn: state.asksOn.filter((each) => each !== site) })),
    onChange: vi.fn((listener: (s: LocalAgentsState) => void) => {
      stateListeners.add(listener);
      return () => stateListeners.delete(listener);
    }),
  };
  const updates = {
    getState: vi.fn(async () => update),
    check: vi.fn(async () => update),
    install: vi.fn(async () => {}),
    onChange: vi.fn((listener: (u: AppUpdate) => void) => {
      updateListeners.add(listener);
      return () => updateListeners.delete(listener);
    }),
  };

  afterEach(() => {
    delete (window as { botdesk?: unknown }).botdesk;
    stateListeners.clear();
    updateListeners.clear();
    vi.clearAllMocks();
  });

  return {
    localAgents,
    updates,
    install({ state: initial = unlinkedComputer, update: initialUpdate = idleUpdate, old = false } = {}) {
      state = initial;
      update = initialUpdate;
      const base = { isDesktop: true, version: old ? "0.1.0" : initial.appVersion, notify: vi.fn(), setWaitingCount: vi.fn() };
      (window as { botdesk?: unknown }).botdesk = old ? base : { ...base, localAgents, updates };
    },
    emit(next) {
      state = next;
      act(() => stateListeners.forEach((listener) => listener(next)));
    },
    emitUpdate(next) {
      update = next;
      act(() => updateListeners.forEach((listener) => listener(next)));
    },
  };
}
