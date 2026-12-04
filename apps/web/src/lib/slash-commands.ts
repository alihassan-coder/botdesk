import type { SlashCommand, Thread } from "@/data/types";

/*
 * Slash commands (GLOSSARY) in the message box: when the menu opens, what matches, and what a
 * message means. The rules mirror the API's (services/slash_command_service.py): a known name right
 * at the start, then the end or a space. Anything else is ordinary text, so "/etc/hosts" stays text.
 */

/** The command name being typed at the start of the box: the letters after the slash so far. */
export interface ActiveSlashCommand {
  query: string;
}

const TYPING = /^\/([a-z-]*)$/i;
const COMMAND = /^\/([a-z][a-z-]*)(?:\s+([\s\S]*))?$/i;

/** The name the caret is in, while everything before the caret is "/" and letters; else null. */
export function activeSlashCommand(text: string, caret: number): ActiveSlashCommand | null {
  const match = TYPING.exec(text.slice(0, caret));
  if (!match) return null;
  // The caret must still be in the first word: "/summarize|" opens it, "/summarize |" doesn't.
  const rest = text.slice(caret);
  return rest === "" || /^[\s]/.test(rest) || /^[a-z-]/i.test(rest) ? { query: match[1] } : null;
}

/** Names that start with the letters first, then titles and descriptions that contain them. */
export function rankSlashCommands(query: string, commands: SlashCommand[]): SlashCommand[] {
  const q = query.toLowerCase();
  if (!q) return commands;
  const byName = commands.filter((c) => c.name.startsWith(q));
  const byWords = commands.filter((c) => !byName.includes(c) && `${c.title} ${c.description}`.toLowerCase().includes(q));
  return [...byName, ...byWords];
}

/** The command a message starts with and the words after it, or null for ordinary text. */
export function parseSlashCommand(text: string, commands: SlashCommand[]): { command: SlashCommand; args: string } | null {
  const match = COMMAND.exec(text.trim());
  const command = match && commands.find((c) => c.name === match[1].toLowerCase());
  return command ? { command, args: (match[2] ?? "").trim() } : null;
}

/** Replaces the name being typed with `/name `, keeping what follows, and says where the caret goes. */
export function insertSlashCommand(text: string, caret: number, name: string): { text: string; caret: number } {
  const after = text.slice(caret).replace(/^[a-z-]*/i, "").replace(/^\s*/, "");
  const head = `/${name} `;
  return { text: head + after, caret: head.length };
}

/** An app command that needs no words (Help, Stop, Approvals) is done when picked; the rest wait for your words. */
export const runsWhenPicked = (command: SlashCommand): boolean => command.kind === "app" && !command.argsHint;

/** The bot a chat's commands are about: a DM's bot, or a group's lead (else its first bot). */
export function chatBotId(thread: Thread): string | undefined {
  if (thread.kind === "dm") return thread.botId;
  return thread.leadBotId ?? thread.participants.find((p) => p.type === "bot")?.id;
}

/**
 * The page an app command opens, with its words filled in; null for one that opens no page.
 * `/routine` starts a routine for the chat's bot, `/forget` searches what it remembers.
 */
export function appCommandPath(name: string, args: string, botId?: string): string | null {
  if (name === "approvals") return "/approvals";
  if (name === "routine") return withQuery("/routines/new", { botId, instructions: args });
  if (name === "forget") return withQuery("/settings/memory", { botId, q: args });
  return null;
}

function withQuery(path: string, params: Record<string, string | undefined>): string {
  const search = new URLSearchParams(Object.entries(params).filter((e): e is [string, string] => !!e[1])).toString();
  return search ? `${path}?${search}` : path;
}
