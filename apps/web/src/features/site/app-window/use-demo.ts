import { useReducer } from "react";

/** The screens the window can show. Chief's settings are the chat with its details panel open. */
export type Screen = "chat" | "approvals" | "routines" | "apps";
export type PanelTab = "Details" | "Tools" | "Memory";
export type Decision = "approved" | "denied";

export interface DemoState {
  screen: Screen;
  /** Whose chat is open. */
  botId: string;
  panel: boolean;
  panelTab: PanelTab;
  decided: Record<string, Decision>;
  approvalsTab: "waiting" | "decided";
  /** Routines switched off, deleted, running now, and those that just ran. */
  off: string[];
  deleted: string[];
  running: string[];
  ranNow: string[];
  /** Apps connected, by catalogue id: Gmail to start with, as in the demo. */
  connected: string[];
  /** Chats the visitor has opened: their unread counts are gone. */
  seen: string[];
  /** What the visitor typed into each bot's chat, with the bot's answer once it has one. */
  typed: Record<string, { text: string; answered: boolean }[]>;
}

export type DemoAction =
  | { type: "open"; screen: Screen; botId?: string; panel?: boolean }
  | { type: "panel"; open: boolean }
  | { type: "panelTab"; tab: PanelTab }
  | { type: "decide"; id: string; decision: Decision }
  | { type: "approvalsTab"; tab: DemoState["approvalsTab"] }
  | { type: "toggleRoutine"; id: string }
  | { type: "deleteRoutine"; id: string }
  | { type: "runRoutine"; id: string; phase: "start" | "end" }
  | { type: "connect"; id: string; on: boolean }
  | { type: "say"; botId: string; text: string }
  | { type: "answer"; botId: string };

const INITIAL: DemoState = {
  screen: "chat",
  botId: "chief",
  panel: false,
  panelTab: "Details",
  decided: {},
  approvalsTab: "waiting",
  off: [],
  deleted: [],
  running: [],
  ranNow: [],
  connected: ["gmail"],
  seen: ["chief"],
  typed: {},
};

const toggle = (list: string[], id: string, on: boolean) => (on ? [...new Set([...list, id])] : list.filter((each) => each !== id));

function reduce(state: DemoState, action: DemoAction): DemoState {
  switch (action.type) {
    case "open":
      return {
        ...state,
        screen: action.screen,
        botId: action.botId ?? state.botId,
        panel: action.panel ?? state.panel,
        seen: action.screen === "chat" && action.botId ? toggle(state.seen, action.botId, true) : state.seen,
      };
    case "panel":
      return { ...state, panel: action.open };
    case "panelTab":
      return { ...state, panelTab: action.tab };
    case "decide":
      return { ...state, decided: { ...state.decided, [action.id]: action.decision } };
    case "approvalsTab":
      return { ...state, approvalsTab: action.tab };
    case "toggleRoutine":
      return { ...state, off: toggle(state.off, action.id, !state.off.includes(action.id)) };
    case "deleteRoutine":
      return { ...state, deleted: toggle(state.deleted, action.id, true) };
    case "runRoutine":
      return action.phase === "start"
        ? { ...state, running: toggle(state.running, action.id, true) }
        : { ...state, running: toggle(state.running, action.id, false), ranNow: toggle(state.ranNow, action.id, true) };
    case "connect":
      return { ...state, connected: toggle(state.connected, action.id, action.on) };
    case "say": {
      const said = state.typed[action.botId] ?? [];
      return { ...state, typed: { ...state.typed, [action.botId]: [...said, { text: action.text, answered: false }] } };
    }
    case "answer": {
      const said = (state.typed[action.botId] ?? []).map((each) => ({ ...each, answered: true }));
      return { ...state, typed: { ...state.typed, [action.botId]: said } };
    }
  }
}

/** The window's sample data and what the visitor has done to it. Nothing leaves the page. */
export function useDemo() {
  return useReducer(reduce, INITIAL);
}

export type Dispatch = (action: DemoAction) => void;
