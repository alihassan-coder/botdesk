import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, Check, CircleAlert, Clock, Copy, LoaderCircle, Maximize2, Minimize2, Terminal } from "lucide-react";
import { TimeAgo } from "@/components/time-ago";
import { actions } from "@/data/store";
import type { Bot, ComputerCommand } from "@/data/types";
import { parseAnsi, plainText, type AnsiColor, type AnsiSpan } from "@/lib/ansi";
import { askEvery } from "@/lib/quiet";
import { cn } from "@/lib/utils";

/** How often the terminal asks for new commands while it's on screen. */
export const TERMINAL_POLL_MS = 3_000;
/** Longer outputs fold to their last lines until opened. */
const FOLDED_LINES = 12;
/** Within this many pixels of the end counts as "at the end": new output scrolls into view. */
const AT_END_PX = 32;

type Tone = "ok" | "bad" | "wait" | "run";

/** A word or two on how a command went, for people (not the raw status). */
export function commandState(command: ComputerCommand): { label: string; tone: Tone } {
  if (command.status === "waiting_approval") return { label: "Waiting for approval", tone: "wait" };
  if (command.status === "running" || command.status === "ready") return { label: "Running", tone: "run" };
  if (command.status === "denied") return { label: "Denied", tone: "bad" };
  if (command.status === "expired") return { label: "Not approved in time", tone: "bad" };
  if (command.status === "failed") return { label: "Failed", tone: "bad" };
  if (command.exitCode !== undefined && command.exitCode !== 0) return { label: `Exit ${command.exitCode}`, tone: "bad" };
  return { label: command.seconds !== undefined ? `Done in ${command.seconds}s` : "Done", tone: "ok" };
}

/** "0:07", "1:12", "12:03": how long a command has been running. */
export function elapsed(fromIso: string, now: number): string {
  const total = Math.max(0, Math.floor((now - Date.parse(fromIso)) / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** What changed between two loads, to skip re-rendering a list that didn't. */
const signatureOf = (commands: ComputerCommand[]) =>
  commands.map((c) => `${c.id}:${c.status}:${c.exitCode ?? ""}:${c.output?.length ?? 0}`).join("|");

const TONE_TEXT: Record<Tone, string> = {
  ok: "text-emerald-400",
  bad: "text-red-400",
  wait: "text-amber-300",
  run: "text-sky-300",
};

const ANSI_TEXT: Record<AnsiColor, string> = {
  red: "text-red-400",
  green: "text-emerald-400",
  yellow: "text-amber-300",
  blue: "text-sky-400",
  magenta: "text-fuchsia-400",
  cyan: "text-cyan-300",
  white: "text-zinc-50",
  gray: "text-zinc-500",
};

/**
 * The Computer tab's terminal: the commands a bot ran on its cloud computer, each with its output
 * in the program's own colours and how it went, newest at the bottom, as they happen (asked again
 * every few seconds while the page is in view). Only commands from chats you're in.
 *
 * It follows new output while you're at the end; scrolled up to read, it stays put and a "new"
 * button takes you back down. Only the terminal scrolls, never the panel around it.
 */
export function ComputerTerminal({ bot }: { bot: Bot }) {
  const [commands, setCommands] = useState<ComputerCommand[] | null>(null);
  const [tall, setTall] = useState(false);
  const [unseen, setUnseen] = useState(0);
  const viewport = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const signature = useRef<string | null>(null); // null until the first load, so an empty first load still shows
  const seen = useRef<string[]>([]);
  // The command still going (the newest, if several), whose time the header shows.
  const going = commands?.findLast((c) => commandState(c).tone === "run");
  const now = useNow(going !== undefined);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      if (document.visibilityState !== "visible") return;
      const loaded = await actions.loadComputerActivity(bot.id);
      if (!alive || !loaded) return;
      const next = signatureOf(loaded);
      if (next === signature.current) return; // nothing new: no re-render, no jump
      signature.current = next;
      setCommands(loaded);
    };
    void load();
    const stop = askEvery(TERMINAL_POLL_MS, () => void load());
    const onVisible = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      stop();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [bot.id]);

  const toEnd = useCallback((behavior: ScrollBehavior) => {
    const el = viewport.current;
    if (!el) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: el.scrollHeight, behavior: reduced ? "auto" : behavior });
    atEnd.current = true;
    setUnseen(0);
  }, []);

  // New output: follow it at the end (the first load lands there at once); scrolled up, count it instead.
  useLayoutEffect(() => {
    if (!commands) return;
    const before = seen.current;
    seen.current = commands.map((c) => c.id);
    const fresh = commands.filter((c) => !before.includes(c.id)).length;
    if (before.length === 0 || atEnd.current) toEnd(before.length === 0 ? "auto" : "smooth");
    else if (fresh > 0) setUnseen((n) => n + fresh);
  }, [commands, toEnd]);

  // A taller or shorter terminal keeps you at the end if you were there.
  useLayoutEffect(() => {
    if (atEnd.current) toEnd("auto");
  }, [tall, toEnd]);

  if (commands === null) return null;
  const last = commands.at(-1);
  const lastState = last ? commandState(last) : undefined;

  return (
    <section aria-label={`${bot.name}'s terminal`} className="flex flex-col gap-2">
      <div className="relative overflow-hidden rounded-xl bg-zinc-950 text-zinc-100 shadow-sm ring-1 ring-zinc-900/10 dark:bg-black dark:ring-white/10">
        <header className="flex h-9 items-center gap-2 border-b border-white/[0.07] px-3 text-xs text-zinc-400">
          <Terminal className="size-3.5" aria-hidden />
          <span className="font-medium text-zinc-200">Terminal</span>
          <span aria-hidden className="text-zinc-700">/</span>
          {going ? (
            <span className="flex min-w-0 items-center gap-1.5 text-sky-300">
              <span className="relative flex size-1.5">
                <span className="absolute inline-flex size-full rounded-full bg-sky-400 opacity-75 motion-safe:animate-ping" />
                <span className="relative inline-flex size-1.5 rounded-full bg-sky-400" />
              </span>
              Running <span className="tabular-nums">{elapsed(going.at, now)}</span>
            </span>
          ) : (
            <span className="truncate">{commands.length === 0 ? `${bot.name}'s computer` : commands.length === 1 ? "1 command" : `${commands.length} commands`}</span>
          )}
          <button
            type="button"
            onClick={() => setTall((t) => !t)}
            aria-pressed={tall}
            aria-label={tall ? "Make the terminal smaller" : "Make the terminal taller"}
            className="ml-auto grid size-6 place-items-center rounded-md text-zinc-400 outline-none hover:bg-white/10 hover:text-zinc-100 focus-visible:ring-2 focus-visible:ring-sky-400/60"
          >
            {tall ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
          </button>
        </header>

        {commands.length === 0 ? (
          <p className="px-3 py-6 text-center font-sans text-sm text-zinc-500">
            No commands yet. What {bot.name} runs on its computer shows here as it happens.
          </p>
        ) : (
          <div
            ref={viewport}
            tabIndex={0}
            aria-label="Commands and their output"
            onScroll={(e) => {
              const el = e.currentTarget;
              atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < AT_END_PX;
              if (atEnd.current) setUnseen(0);
            }}
            // Its height animates when made taller or smaller: once it settles, still at the end.
            onTransitionEnd={() => {
              if (atEnd.current) toEnd("auto");
            }}
            className={cn(
              "overflow-y-auto overscroll-contain px-3 py-2.5 font-mono text-[12.5px] leading-5 outline-none motion-safe:transition-[max-height] motion-safe:duration-300 focus-visible:ring-2 focus-visible:ring-sky-400/40 focus-visible:ring-inset",
              "[scrollbar-color:var(--color-zinc-700)_transparent] [scrollbar-width:thin]",
              tall ? "max-h-[70vh]" : "max-h-80",
            )}
          >
            <ol className="flex flex-col">
              {commands.map((command) => (
                <CommandEntry key={command.id} command={command} now={commandState(command).tone === "run" ? now : undefined} />
              ))}
            </ol>
          </div>
        )}

        {unseen > 0 && (
          <button
            type="button"
            onClick={() => toEnd("smooth")}
            className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full bg-zinc-800 px-3 py-1 font-sans text-xs font-medium text-zinc-100 shadow-lg ring-1 ring-white/10 outline-none hover:bg-zinc-700 focus-visible:ring-2 focus-visible:ring-sky-400/60 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-2"
          >
            <ArrowDown className="size-3.5" aria-hidden />
            {unseen === 1 ? "1 new command" : `${unseen} new commands`}
          </button>
        )}
      </div>
      <p role="status" className="sr-only">
        {last && lastState ? `${last.command}: ${lastState.label}` : ""}
      </p>
    </section>
  );
}

/** The time now, ticking each second only while `on` (a command is running). */
function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0); // catch up at once when a command starts
    const timer = setInterval(tick, 1000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [on]);
  return now;
}

const CommandEntry = memo(function CommandEntry({ command, now }: { command: ComputerCommand; now?: number }) {
  const [open, setOpen] = useState(false);
  const state = commandState(command);
  const output = (command.output ?? "").replace(/^(?:[ \t]*\r?\n)+|\s+$/g, ""); // no blank lines around it
  const lines = useMemo(() => {
    const parsed = parseAnsi(output);
    return parsed.length === 1 && parsed[0].length === 0 ? [] : parsed;
  }, [output]);
  const folded = !open && lines.length > FOLDED_LINES;
  const shown = folded ? lines.slice(-FOLDED_LINES) : lines;
  const Icon = state.tone === "ok" ? Check : state.tone === "bad" ? CircleAlert : state.tone === "wait" ? Clock : LoaderCircle;

  return (
    <li
      className={cn(
        "group/cmd relative flex flex-col gap-1 border-t border-white/[0.06] py-2.5 first:border-t-0 first:pt-0.5 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-300",
        state.tone === "run" && "before:absolute before:inset-y-2.5 before:-left-3 before:w-0.5 before:rounded-full before:bg-sky-400 first:before:top-0.5",
        state.tone === "wait" && "before:absolute before:inset-y-2.5 before:-left-3 before:w-0.5 before:rounded-full before:bg-amber-300 first:before:top-0.5",
      )}
    >
      {/* The command gets the whole width (the details panel is narrow); how it went goes on the line below. */}
      <div className="flex items-start gap-2">
        <span className="shrink-0 font-semibold text-emerald-400 select-none" aria-hidden>$</span>
        <span className="min-w-0 flex-1 break-words whitespace-pre-wrap text-zinc-50">{command.command}</span>
        <CopyButton text={() => command.command} label="Copy command" />
      </div>
      <p className="flex flex-wrap items-center gap-x-1.5 pl-4 font-sans text-[11px] text-zinc-500">
        <span className={cn("flex items-center gap-1 font-medium", TONE_TEXT[state.tone])}>
          <Icon className={cn("size-3", state.tone === "run" && "motion-safe:animate-spin")} aria-hidden />
          {state.tone === "run" && now !== undefined ? <span className="tabular-nums">{elapsed(command.at, now)}</span> : state.label}
        </span>
        <span aria-hidden>·</span>
        {command.cwd && command.cwd !== "~" && <span className="max-w-full truncate">in {command.cwd}</span>}
        {command.cwd && command.cwd !== "~" && <span aria-hidden>·</span>}
        <TimeAgo iso={command.at} />
        {command.tool === "computer.start_app" && <span className="rounded bg-white/10 px-1 text-zinc-300">app</span>}
      </p>
      {lines.length > 0 && (
        <div className="relative mt-0.5 pl-4">
          {folded && (
            <button
              type="button"
              onClick={() => setOpen(true)}
              className="mb-1 font-sans text-[11px] text-zinc-400 underline-offset-2 outline-none hover:text-zinc-200 hover:underline focus-visible:text-zinc-100 focus-visible:underline"
            >
              Show all {lines.length} lines
            </button>
          )}
          <pre className="break-words whitespace-pre-wrap text-zinc-300">
            {shown.map((spans, i) => (
              <AnsiLine key={i} spans={spans} last={i === shown.length - 1} />
            ))}
          </pre>
          {open && lines.length > FOLDED_LINES && (
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="mt-1 font-sans text-[11px] text-zinc-400 underline-offset-2 outline-none hover:text-zinc-200 hover:underline focus-visible:text-zinc-100 focus-visible:underline"
            >
              Show less
            </button>
          )}
          {/* Floats over the output's corner, so it takes no room while hidden. */}
          <CopyButton text={() => plainText(output)} label="Copy output" className="absolute top-0 right-0 bg-zinc-900 ring-1 ring-white/10 dark:bg-zinc-950" />
        </div>
      )}
      {command.error && lines.length === 0 && <p className="pl-4 font-sans text-xs text-red-300">{command.error}</p>}
    </li>
  );
});

function AnsiLine({ spans, last }: { spans: AnsiSpan[]; last: boolean }) {
  return (
    <>
      {spans.map((span, i) => (
        <span key={i} className={cn(span.color && ANSI_TEXT[span.color], span.bold && "font-semibold", span.dim && "opacity-60")}>
          {span.text}
        </span>
      ))}
      {!last && "\n"}
    </>
  );
}

/** Copies `text()` (worked out on click, not on every render) and says so for a moment. */
function CopyButton({ text, label, className }: { text: () => string; label: string; className?: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);

  return (
    <button
      type="button"
      aria-label={copied ? "Copied" : label}
      onClick={() => {
        navigator.clipboard
          ?.writeText(text())
          .then(() => setCopied(true))
          .catch(() => {});
      }}
      className={cn(
        "grid size-5 shrink-0 place-items-center rounded text-zinc-500 opacity-0 outline-none hover:text-zinc-100 focus-visible:text-zinc-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-sky-400/60 group-hover/cmd:opacity-100 pointer-coarse:opacity-100 motion-safe:transition-opacity",
        copied && "text-emerald-400 opacity-100",
        className,
      )}
    >
      {copied ? <Check className="size-3" aria-hidden /> : <Copy className="size-3" aria-hidden />}
    </button>
  );
}
