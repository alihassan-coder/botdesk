import { useEffect, useRef, useState } from "react";
import { Check, CircleAlert, Clock, LoaderCircle, Terminal } from "lucide-react";
import { actions } from "@/data/store";
import type { Bot, ComputerCommand } from "@/data/types";
import { cn } from "@/lib/utils";

/** How often the terminal asks for new commands while it's on screen. */
export const TERMINAL_POLL_MS = 3_000;
/** Longer outputs fold to their last lines until opened. */
const FOLDED_LINES = 12;

/** A word or two on how a command went, for people (not the raw status). */
export function commandState(command: ComputerCommand): { label: string; tone: "ok" | "bad" | "wait" | "run" } {
  if (command.status === "waiting_approval") return { label: "Waiting for approval", tone: "wait" };
  if (command.status === "running" || command.status === "ready") return { label: "Running", tone: "run" };
  if (command.status === "denied") return { label: "Denied", tone: "bad" };
  if (command.status === "expired") return { label: "Not approved in time", tone: "bad" };
  if (command.status === "failed") return { label: "Failed", tone: "bad" };
  if (command.exitCode !== undefined && command.exitCode !== 0) return { label: `Exit ${command.exitCode}`, tone: "bad" };
  return { label: command.seconds !== undefined ? `Done in ${command.seconds}s` : "Done", tone: "ok" };
}

/**
 * The Computer tab's terminal: the commands the bot ran on its cloud computer, each with its output
 * and how it went, newest at the bottom, as they happen (asked again every few seconds while the
 * page is in view). Only commands from chats you're in.
 */
export function ComputerTerminal({ bot }: { bot: Bot }) {
  const [commands, setCommands] = useState<ComputerCommand[] | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const lastId = useRef<string | undefined>(undefined);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      if (document.visibilityState !== "visible") return;
      const loaded = await actions.loadComputerActivity(bot.id);
      if (alive && loaded) setCommands(loaded);
    };
    void load();
    const timer = setInterval(() => void load(), TERMINAL_POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [bot.id]);

  // A new command scrolls into view; a refresh of the same list doesn't move you.
  useEffect(() => {
    const newest = commands?.at(-1)?.id;
    if (newest && newest !== lastId.current) end.current?.scrollIntoView({ block: "nearest" });
    lastId.current = newest;
  }, [commands]);

  if (commands === null) return null;
  return (
    <section aria-label={`${bot.name}'s terminal`} className="flex flex-col gap-2">
      <h4 className="flex items-center gap-1.5 text-sm font-medium">
        <Terminal className="size-4" aria-hidden /> Terminal
      </h4>
      {commands.length === 0 ? (
        <p className="text-sm text-muted-foreground">No commands yet. What {bot.name} runs on its computer shows here as it happens.</p>
      ) : (
        <div className="max-h-96 overflow-y-auto rounded-xl bg-zinc-950 p-3 font-mono text-xs leading-5 text-zinc-100 dark:bg-black">
          <ol className="flex flex-col gap-3">
            {commands.map((command) => (
              <CommandEntry key={command.id} command={command} />
            ))}
          </ol>
          <div ref={end} />
        </div>
      )}
    </section>
  );
}

function CommandEntry({ command }: { command: ComputerCommand }) {
  const [open, setOpen] = useState(false);
  const state = commandState(command);
  const lines = (command.output ?? "").replace(/\n+$/, "").split("\n");
  const folded = !open && lines.length > FOLDED_LINES;
  const shown = folded ? lines.slice(-FOLDED_LINES) : lines;
  const Icon = state.tone === "ok" ? Check : state.tone === "bad" ? CircleAlert : state.tone === "wait" ? Clock : LoaderCircle;

  return (
    <li className="flex flex-col gap-1">
      <div className="flex items-start gap-2">
        <span className="shrink-0 text-emerald-400" aria-hidden>$</span>
        <span className="min-w-0 flex-1 break-all whitespace-pre-wrap">{command.command}</span>
        <span
          className={cn(
            "flex shrink-0 items-center gap-1 font-sans text-[11px]",
            state.tone === "ok" && "text-emerald-400",
            state.tone === "bad" && "text-red-400",
            state.tone === "wait" && "text-amber-300",
            state.tone === "run" && "text-sky-300",
          )}
        >
          <Icon className={cn("size-3", state.tone === "run" && "motion-safe:animate-spin")} aria-hidden />
          {state.label}
        </span>
      </div>
      {command.cwd && command.cwd !== "~" && <p className="pl-4 text-zinc-500">in {command.cwd}</p>}
      {command.output && (
        <>
          {folded && (
            <button type="button" className="w-fit pl-4 text-left font-sans text-[11px] text-zinc-400 underline-offset-2 hover:underline" onClick={() => setOpen(true)}>
              Show all {lines.length} lines
            </button>
          )}
          <pre className="pl-4 break-all whitespace-pre-wrap text-zinc-300">{shown.join("\n")}</pre>
        </>
      )}
      {command.error && !command.output && <p className="pl-4 font-sans text-red-300">{command.error}</p>}
    </li>
  );
}
