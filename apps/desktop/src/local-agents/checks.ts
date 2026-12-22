/*
 * The fixed checks for local agents, as plain functions: which models and session ids may reach a
 * command line, which API a page may link this computer to, and where a bot's folder is.
 */
import { join } from "node:path";
import type { DetectedAgent, Link } from "./types";

/** A model id an agent may get on its command line (contract: "Safety in the app"). */
export const MODEL_PATTERN = /^[A-Za-z0-9._:/@+][A-Za-z0-9._:/@+-]{0,119}$/;
/** An agent session id to continue. */
const SESSION_ID_PATTERN = /^[A-Za-z0-9._:][A-Za-z0-9._:-]{0,199}$/;

/**
 * Null when `model` may run on `agent`; else the sentence the turn fails with. The model must look
 * like a model id (never an option such as "--x") and be one the agent reported, or `default`.
 */
export function checkTurnModel(model: string, agent: DetectedAgent): string | null {
  if (agent.status !== "ready") return `${agent.name} isn't ready on this computer (${agent.status.replace("_", " ")}).`;
  if (!MODEL_PATTERN.test(model)) return `"${model.slice(0, 40)}" isn't a model name.`;
  if (model === "default" || agent.models.some((m) => m.id === model)) return null;
  return `"${model}" isn't one of ${agent.name}'s models on this computer. Check again in Settings → Local agents.`;
}

export function isSessionId(value: string): boolean {
  return SESSION_ID_PATTERN.test(value);
}

export type LinkResult = { ok: true; link: Link } | { ok: false; error: string };

const DESKTOP_ID = /^[A-Za-z0-9-]{1,64}$/;
const TOKEN = /^bdd_[A-Za-z0-9_-]{20,200}$/;
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1"]);

/**
 * Checks what the page sends to link this computer. The API must be the window's own server; when
 * that server runs on this computer, the API may be on any local port (the dev API at :8000).
 */
export function parseLinkInput(input: unknown, serverOrigin: string): LinkResult {
  if (typeof input !== "object" || input === null) return { ok: false, error: "Nothing to link." };
  const { desktopId, token, apiOrigin } = input as Record<string, unknown>;
  if (typeof desktopId !== "string" || !DESKTOP_ID.test(desktopId)) return { ok: false, error: "That desktop id isn't right." };
  if (typeof token !== "string" || !TOKEN.test(token)) return { ok: false, error: "That desktop token isn't right." };
  if (typeof apiOrigin !== "string") return { ok: false, error: "The server address is missing." };
  const origin = originOf(apiOrigin);
  if (!origin || !isAllowedApi(origin, serverOrigin)) return { ok: false, error: "Desktops link only to the server this window shows." };
  return { ok: true, link: { desktopId, token, apiOrigin: origin } };
}

function originOf(address: string): string | null {
  try {
    const url = new URL(address);
    if (url.username || url.password) return null;
    return url.protocol === "https:" || url.protocol === "http:" ? url.origin : null;
  } catch {
    return null;
  }
}

function isAllowedApi(origin: string, serverOrigin: string): boolean {
  if (origin === serverOrigin) return true;
  const server = new URL(serverOrigin);
  const api = new URL(origin);
  return LOCAL_HOSTS.has(server.hostname) && api.protocol === "http:" && LOCAL_HOSTS.has(api.hostname);
}

/** Names Windows keeps for devices: a folder can't have them. */
const RESERVED = /^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/;

/** `<folder>/<bot handle>`, with the handle cut down to letters, digits and dashes so it stays inside the folder. */
export function botFolder(folder: string, handle: string): string {
  let name = handle
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/, "");
  if (!name) name = "bot";
  if (RESERVED.test(name)) name = `${name}-bot`;
  return join(folder, name);
}

/** A turn's time limit: at least a minute, at most a day (a longer timer would fire at once). */
export const TURN_SECONDS = { min: 60, max: 86_400 } as const;
/** How long an agent may let a question or a call wait: a person's time doesn't count towards the turn's limit. */
export const WAIT_MS = TURN_SECONDS.max * 1000;

export function clampTurnSeconds(seconds: number): number {
  return Math.min(TURN_SECONDS.max, Math.max(TURN_SECONDS.min, Math.floor(seconds)));
}
