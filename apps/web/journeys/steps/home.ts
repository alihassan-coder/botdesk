import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { OwnTool } from "./own-tools";

/** Where the real tools are, each installed by npm in a folder of its own (own-tools.ts). */
const TOOLS_FOLDER = process.env.JOURNEYS_OWN_TOOLS ?? "";
/** Settings of this computer's own that would point BotDesk or a tool at its owner's things, or npm at this repo. */
const OWNERS_SETTINGS = /^(BOTDESK_|CLAUDE|ANTHROPIC_|CODEX|OPENAI_|OPENCODE|npm_|PNPM_|XDG_(CONFIG|DATA|STATE|CACHE|RUNTIME)_)/i;

/** The home folder of a new computer: empty. */
export const newHome = () => mkdtempSync(join(tmpdir(), "botdesk-journey-"));

export const programsOf = (tool: OwnTool) => join(TOOLS_FOLDER, tool.folder, "node_modules", ".bin");

/** What a program on that computer finds in its environment: nothing of the one that runs this but the system's own. */
export function cleanSettings(home: string): Record<string, string> {
  const inherited = Object.entries(process.env).filter(([name, value]) => value !== undefined && !OWNERS_SETTINGS.test(name));
  return { ...(Object.fromEntries(inherited) as Record<string, string>), HOME: home, USERPROFILE: home };
}

export function removeFolder(folder: string) {
  rmSync(folder, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
