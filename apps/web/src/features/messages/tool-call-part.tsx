import type { ToolCallPart as ToolCallPartData } from "@/data/types";
import { previewResult } from "@/lib/computer";
import { CommandPart } from "./command-part";
import { PreviewPart } from "./preview-part";
import { StepLine } from "./step-line";

/** The command a step ran on the bot's cloud computer, when it's one. */
export function commandOf({ tool, args }: ToolCallPartData): string | undefined {
  const command = args?.command;
  return (tool === "computer.run" || tool === "computer.inspect") && typeof command === "string" ? command : undefined;
}

/** The preview a step made, when it's one: a link people want to open, not a step to fold away. */
export function previewOf({ tool, status, result }: ToolCallPartData) {
  return tool === "computer.preview" && status === "succeeded" ? previewResult(result) : undefined;
}

/**
 * A tool the bot used. Most are a line in plain words. A cloud computer's command shows what it ran and
 * its output, and a preview its URL (ADR 0020).
 */
export function ToolCallPart({ part }: { part: ToolCallPartData }) {
  const command = commandOf(part);
  if (command !== undefined) return <CommandPart part={part} command={command} />;
  const preview = previewOf(part);
  if (preview) return <PreviewPart preview={preview} />;
  return <StepLine part={part} />;
}
