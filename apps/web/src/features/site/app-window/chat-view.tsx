import { useEffect, useRef, useState } from "react";
import { ArrowUp, Inbox, Mic, PanelRight, Paperclip } from "lucide-react";
import { cn } from "@/lib/utils";
import { BotPanel } from "./bot-panel";
import { ChiefChat } from "./chief-chat";
import { liveBot } from "./demo-data";
import { Avatar, Btn, TopBar } from "./parts";
import type { DemoState, Dispatch } from "./use-demo";

const ANSWER: Record<string, string> = {
  chief: "On it. I'll split that up, hand each part to the right bot and keep you posted here.",
};
const answerFor = (botId: string) => ANSWER[botId] ?? "On it. I'll post here as soon as it's done, and ask before anything risky.";

/**
 * A bot's chat as the app shows it: its bar (face, name, status, the details button), the
 * messages, and a message box that works. Chief's chat plays; the others show their last exchange.
 * Whatever the visitor sends gets an answer a moment later. The details panel opens on the right.
 */
export function ChatView({ state, act, beat }: { state: DemoState; act: Dispatch; beat: number }) {
  const bot = liveBot(state.botId, state.decided);
  const typed = state.typed[bot.id] ?? [];
  const scroller = useRef<HTMLDivElement>(null);

  // Keep the newest message in view, as a chat does (inside the window, never the page).
  const answered = typed.filter((each) => each.answered).length;
  useEffect(() => {
    const el = scroller.current;
    el?.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [beat, typed.length, answered]);

  return (
    <div className="relative flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          actions={
            <Btn look="ghost" className={cn("w-8 px-0", state.panel && "bg-muted")} onClick={() => act({ type: "panel", open: !state.panel })}>
              <PanelRight />
            </Btn>
          }
        >
          <Avatar botId={bot.id} status={bot.status} />
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[14px] font-semibold">{bot.name}</div>
            <div className="truncate text-[12px] text-muted-foreground">{bot.line}</div>
          </div>
        </TopBar>
        <div ref={scroller} className="tour-scroll min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex w-full max-w-[620px] flex-col gap-3 px-5 py-4 text-[13.5px] leading-snug">
            <span className="self-center rounded-full bg-muted px-2.5 py-0.5 text-[11.5px] text-muted-foreground">Today</span>
            {bot.chat ? (
              <>
                <p className="max-w-[82%] self-end rounded-2xl bg-foreground px-3.5 py-2.5 text-background">{bot.chat.you}</p>
                <div className="w-fit max-w-[88%] rounded-2xl bg-muted px-3.5 py-2.5">{bot.chat.bot}</div>
                {bot.status === "waiting-approval" || bot.status === "error" ? (
                  <Btn className="self-start" onClick={() => act({ type: "open", screen: "approvals" })}>
                    <Inbox /> Open Approvals
                  </Btn>
                ) : null}
              </>
            ) : (
              <ChiefChat beat={beat} />
            )}
            {typed.map(({ text, answered }, i) => (
              <div key={i} className="flex flex-col gap-3">
                <p className="tour-rise max-w-[82%] self-end rounded-2xl bg-foreground px-3.5 py-2.5 text-background">{text}</p>
                {answered ? (
                  <div className="tour-rise w-fit max-w-[88%] rounded-2xl bg-muted px-3.5 py-2.5">{answerFor(bot.id)}</div>
                ) : (
                  <span className="tour-rise flex w-fit gap-1 rounded-2xl bg-muted px-3.5 py-3.5" aria-label="Typing">
                    {[0, 1, 2].map((dot) => (
                      <span key={dot} className="tour-typing size-1.5 rounded-full bg-muted-foreground" style={{ animationDelay: `${dot * 140}ms` }} />
                    ))}
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
        <Composer name={bot.name} onSend={(text) => {
          act({ type: "say", botId: bot.id, text });
          window.setTimeout(() => act({ type: "answer", botId: bot.id }), 1200);
        }} />
      </div>
      {state.panel && <BotPanel state={state} act={act} />}
    </div>
  );
}

/** The message box: type, press Enter or the arrow, and it's sent. */
function Composer({ name, onSend }: { name: string; onSend: (text: string) => void }) {
  const [text, setText] = useState("");
  const send = () => {
    const clean = text.trim();
    if (!clean) return;
    onSend(clean);
    setText("");
  };
  return (
    <form
      className="mx-auto mb-3 w-[calc(100%-40px)] max-w-[620px] shrink-0 rounded-2xl border bg-background px-3.5 pt-2.5 pb-2 shadow-xs"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <input
        tabIndex={-1}
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder={`Message ${name}`}
        className="w-full bg-transparent text-[13.5px] outline-none placeholder:text-muted-foreground"
      />
      <div className="mt-1.5 flex items-center gap-2 text-muted-foreground">
        <Paperclip className="size-4" />
        <Mic className="size-4" />
        <button
          type="submit"
          tabIndex={-1}
          disabled={!text.trim()}
          className="ml-auto grid size-7 cursor-pointer place-items-center rounded-full bg-primary text-primary-foreground transition-opacity disabled:cursor-default disabled:opacity-30"
        >
          <ArrowUp className="size-4" />
        </button>
      </div>
    </form>
  );
}
