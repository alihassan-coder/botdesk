import type { Template } from "@/data/types";

/**
 * What stands between you and a marketplace bot doing its job: nothing, or the one thing to do first.
 * Pure, so the card only has to say it.
 */
export type TemplateNeeds =
  | { kind: "ready"; with?: string }
  /** An app nobody has connected yet. `canConnect`: this server is set up for it. */
  | { kind: "app"; app: string; canConnect: boolean }
  /** No AI key or plan the bot could think with. */
  | { kind: "model" }
  /** No coding tool ready on this member's computer. */
  | { kind: "local-agent" };

export interface TemplateSurroundings {
  /** Apps with an account this member's bots can use. */
  connectedApps: ReadonlySet<string>;
  /** Apps this server can sign people in to. */
  connectableApps: ReadonlySet<string>;
  hasModel: boolean;
  /** The local agent that's ready on this member's computer ("Claude Code"). */
  localAgent?: string;
}

export function templateNeeds({ plugins, needsLocalAgent }: Pick<Template, "plugins" | "needsLocalAgent">, around: TemplateSurroundings): TemplateNeeds {
  if (needsLocalAgent) return around.localAgent ? { kind: "ready", with: around.localAgent } : { kind: "local-agent" };
  if (!around.hasModel) return { kind: "model" };
  const missing = plugins.find((id) => !around.connectedApps.has(id));
  return missing ? { kind: "app", app: missing, canConnect: around.connectableApps.has(missing) } : { kind: "ready" };
}
