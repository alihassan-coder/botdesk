import { useEffect, useId, useState } from "react";
import { Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { actions, useBotTrust } from "@/data/store";
import type { ActionKind, Bot, BotTrust as TrustRecord, Promotion } from "@/data/types";
import { limitsLine, trustHeadline } from "@/lib/trust-text";
import { KindRow } from "./kind-row";
import { LatestDecisions } from "./latest-decisions";
import { PromotionNote } from "./promotion-note";

/** Kinds it still asks about that show at once; the rest wait behind "Show more". */
const FIRST = 5;

/** A person's own answer always shows: what it does alone, what it lost, a "never". */
const canWait = ({ state, why }: ActionKind) => state === "on-its-way" || (state === "always-asks" && why !== "never");

/**
 * A bot's record as an employee (ADR 0041), in its details: what it does by itself and since when, what
 * it's earning, what it always asks for, the one thing it asks you, and the latest decisions. Everything
 * is worked out from the approvals and approval rules, fresh each time the pane opens.
 */
export function BotTrust({ bot }: { bot: Bot }) {
  const load = useBotTrust(bot.id);
  const headingId = useId();
  useEffect(() => {
    void actions.loadBotTrust(bot.id);
  }, [bot.id]);
  const record = load?.record;

  return (
    <section aria-labelledby={headingId} aria-busy={load?.loading} className="flex flex-col gap-2 text-sm">
      <h3 id={headingId} className="text-muted-foreground">What it does by itself</h3>
      {load?.error && !record && <p role="alert" className="text-xs text-destructive">{load.error}</p>}
      {record && (
        <>
          <p className="text-pretty">{trustHeadline(record)}</p>
          <Kinds key={bot.id} record={record} botId={bot.id} headingId={headingId} />
          <LatestDecisions counts={record.counts} latest={record.latest} />
        </>
      )}
    </section>
  );
}

function Kinds({ record, botId, headingId }: { record: TrustRecord; botId: string; headingId: string }) {
  // Your answer stays in the question's place until the pane opens again, or the bot asks something else.
  const [answered, setAnswered] = useState<Promotion>();
  const [showAll, setShowAll] = useState(false);
  const asks = record.level === "ask-before-acting" || record.level === "autonomous";
  // At a level that never asks, only what a person saved is worth a line: it counts again at a stricter one.
  const kinds = asks ? record.kinds : record.kinds.filter((kind) => kind.state === "by-itself");
  const note = record.question ?? answered;
  const hidden = showAll ? [] : kinds.filter(canWait).slice(FIRST);
  const shown = kinds.filter((kind) => !hidden.includes(kind));
  if (!note && shown.length === 0 && record.limits.length === 0) return null;

  return (
    <>
      <ul aria-labelledby={headingId} className="divide-y overflow-hidden rounded-xl border">
        {note && (
          <li className="bg-brand/5 p-3">
            <PromotionNote
              promotion={note}
              onAnswer={(answer) => setAnswered(answer ? { ...note, status: answer === "yes" ? "accepted" : answer } : undefined)}
            />
          </li>
        )}
        {shown.map((kind) => <KindRow key={kind.key} kind={kind} botId={botId} />)}
        {record.limits.length > 0 && (
          <li className="flex items-start gap-2 p-3 text-xs text-muted-foreground">
            <Lock className="mt-px size-3.5 shrink-0" aria-hidden />
            <span className="text-pretty">Always asks: {limitsLine(record.limits).toLowerCase()}.</span>
          </li>
        )}
      </ul>
      {hidden.length > 0 && (
        <Button size="sm" variant="ghost" className="min-h-11 self-start sm:min-h-0" onClick={() => setShowAll(true)}>
          Show {hidden.length} more
        </Button>
      )}
      {kinds.some((kind) => kind.state === "on-its-way") && (
        <p className="text-xs text-pretty text-muted-foreground">Once enough in a row are approved without a change, it asks to do that by itself.</p>
      )}
    </>
  );
}
