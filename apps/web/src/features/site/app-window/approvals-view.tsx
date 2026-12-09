import { useState, type CSSProperties } from "react";
import { Check, KeyRound, Pencil, ShieldAlert, X } from "lucide-react";
import { RISK } from "@/features/approvals/risk";
import { cn } from "@/lib/utils";
import { APPROVALS, BY_ID, type DemoApproval } from "./demo-data";
import { Avatar, Btn, PageTitle, TopBar } from "./parts";
import type { DemoState, Dispatch } from "./use-demo";

/** One the demo has already decided, so Decided isn't empty. */
const EARLIER = { title: "Post the weekly summary in #general", bot: "chief", outcome: "Approved by you · Nov 11" };

/**
 * Approvals, as the app lays it out: Waiting and Decided, each request with its risk, why it was
 * asked, the email in full, and Approve, Edit and Deny, all working. A decided card stays where it
 * was and says what happened, so nothing jumps; it's listed under Decided too.
 */
export function ApprovalsView({ state, act }: { state: DemoState; act: Dispatch }) {
  const decidedNow = APPROVALS.filter((each) => state.decided[each.id]);
  const waiting = APPROVALS.length - decidedNow.length;
  const tab = state.approvalsTab;
  return (
    <>
      <TopBar>
        <span className="text-[14px] font-semibold">Approvals</span>
      </TopBar>
      <div className="tour-scroll min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[600px] px-5 py-6 text-[13px]">
          <PageTitle title="Approvals" line="Bots stop and ask before anything risky. Nothing happens until someone decides." />
          <div className="tour-rise mt-4 inline-flex gap-0.5 rounded-lg bg-muted p-0.5" style={{ "--i": 1 } as CSSProperties}>
            {(["waiting", "decided"] as const).map((each) => (
              <button
                key={each}
                type="button"
                tabIndex={-1}
                onClick={() => act({ type: "approvalsTab", tab: each })}
                className={cn("cursor-pointer rounded-md px-2.5 py-1 transition-colors", tab === each ? "bg-background font-medium shadow-sm" : "text-muted-foreground")}
              >
                {each === "waiting" ? `Waiting · ${waiting}` : `Decided · ${decidedNow.length + 1}`}
              </button>
            ))}
          </div>
          <div key={tab} className="mt-5 space-y-5">
            {tab === "waiting" &&
              APPROVALS.map((approval, i) => (
                <Request key={approval.id} order={i + 2} approval={approval} decision={state.decided[approval.id]} act={act} />
              ))}
            {tab === "decided" && (
              <ul className="space-y-2">
                {[...decidedNow.map((each) => ({ title: each.title, bot: each.botId, outcome: `${state.decided[each.id] === "approved" ? "Approved" : "Denied"} by you · just now` })), EARLIER].map(
                  ({ title, bot, outcome }, i) => (
                    <li key={title} className="tour-rise flex items-center gap-3 rounded-xl border p-3" style={{ "--i": i } as CSSProperties}>
                      <Avatar botId={bot} size="sm" plain />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{title}</span>
                        <span className="block text-[12px] text-muted-foreground">{outcome}</span>
                      </span>
                    </li>
                  ),
                )}
              </ul>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

function Request({ approval, decision, order, act }: { approval: DemoApproval; decision?: "approved" | "denied"; order: number; act: Dispatch }) {
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState(approval.email?.body ?? "");
  const bot = BY_ID[approval.botId];
  const { label, icon: Icon } = RISK[approval.risk];
  const decide = (choice: "approved" | "denied") => {
    setEditing(false);
    act({ type: "decide", id: approval.id, decision: choice });
  };
  return (
    <div className="tour-rise" style={{ "--i": order } as CSSProperties}>
      <div className="mb-1.5 flex items-center gap-2">
        <Avatar botId={bot.id} size="sm" plain />
        <span className="font-medium">{bot.name}</span>
        <span className="text-muted-foreground">in your chat</span>
        <span className="ml-auto text-[12px] text-muted-foreground">Nov 12</span>
      </div>
      <div className={cn("rounded-2xl border p-4 transition-colors duration-300", decision ? "border-border" : "border-brand/35")}>
        <div className="flex items-center gap-1.5 text-[12px] font-medium text-brand">
          <Icon className="size-3.5" /> {label}
        </div>
        <div className="mt-1 text-[14px] font-semibold">{approval.title}</div>
        <div className="text-muted-foreground">{approval.detail}</div>
        <div className="mt-1 text-[11.5px] text-muted-foreground">{approval.why}</div>
        {approval.readOutside && !decision && (
          <div className="mt-3 flex gap-2 rounded-xl border border-amber-400/50 bg-amber-400/10 p-3">
            <ShieldAlert className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <span>
              <span className="block font-medium">This bot read outside content first</span>
              <span className="text-muted-foreground">Text from an email or web page can try to trick a bot. Check the details before you approve.</span>
            </span>
          </div>
        )}
        {approval.email && (
          <dl className="mt-3 grid grid-cols-[64px_1fr] gap-x-3 gap-y-1.5 rounded-xl bg-muted/70 p-3 text-[12.5px]">
            <dt className="text-muted-foreground">To</dt>
            <dd>{approval.email.to}</dd>
            <dt className="text-muted-foreground">Subject</dt>
            <dd>{approval.email.subject}</dd>
            <dt className="text-muted-foreground">Body</dt>
            <dd>
              {editing ? (
                <textarea
                  tabIndex={-1}
                  value={body}
                  onChange={(event) => setBody(event.target.value)}
                  rows={3}
                  className="w-full resize-none rounded-md border bg-background px-2 py-1 outline-none focus:border-foreground/40"
                />
              ) : (
                body
              )}
            </dd>
          </dl>
        )}
        <div className="mt-3 grid">
          <div inert={!!decision} className={cn("flex items-center gap-2 [grid-area:1/1] transition-opacity duration-200", decision && "invisible opacity-0")}>
            <Btn look="solid" onClick={() => decide("approved")}>
              {approval.risk === "credential" ? <KeyRound /> : <Check />}
              {approval.risk === "credential" ? "Take over" : editing ? "Approve edit" : "Approve"}
            </Btn>
            {approval.email && (
              <Btn onClick={() => setEditing((open) => !open)} className={cn(editing && "bg-muted")}>
                <Pencil /> Edit
              </Btn>
            )}
            <Btn look="ghost" onClick={() => decide("denied")}>
              <X /> Deny
            </Btn>
          </div>
          <div className={cn("flex items-center gap-1.5 font-medium [grid-area:1/1] transition-opacity duration-300", !decision && "invisible opacity-0", decision === "denied" ? "text-muted-foreground" : "text-success")}>
            {decision === "denied" && (
              <>
                <X className="size-4" /> Denied. {bot.name} won&apos;t do it.
              </>
            )}
            {decision === "approved" && (
              <>
                <Check className="size-4" strokeWidth={2.5} />
                {approval.risk === "credential" ? "You're in. Bug Fixer is running the test again." : `Approved. ${bot.name} sent it.`}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
