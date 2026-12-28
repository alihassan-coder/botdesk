import { useId } from "react";
import { ChevronRight, EyeOff, Globe, History } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { Approval, HeldRequest } from "@/data/types";
import { cn } from "@/lib/utils";
import { WindowPicture } from "./window-picture";

type SentField = HeldRequest["fields"][number];

const COVERED = { private: "Not shown: a password, card or code", typed: "Not shown: typed in the window by a person" };
/** What it comes to, however the page calls it. Only for what stands first: everything is shown either way. */
const IS_TOTAL = /(?:^|[^a-z])(?:total|amount|sum|betrag|summe|montant|importe|importo|totaal|kwota|tutar|valor)(?:$|[^a-z])/i;
const isTotal = ({ label, value }: SentField) => IS_TOTAL.test(label.split(" · ").at(-1) ?? "") && /\d/.test(value);
/** What it comes to, then in which currency, then the rest in the page's own order. */
const place = (field: SentField) => (isTotal(field) ? 0 : /(?:^|[^a-z])currency$/i.test(field.label) ? 1 : 2);
/** Any amount stands out where it is, so one with another name isn't lost below a "total" of the page's choice. */
const isMoney = ({ label, value }: SentField) => /[$€£¥₹]\s?\d|\d\s?[$€£¥₹]|^\d[\d.,]*[.,]\d{2}$/.test(value) || (/price|cost|fee|charge|limit|balance|preis|prix|precio/i.test(label) && /\d/.test(value));

/**
 * What a page in the bot's browser wants to send, held until you decide (ADR 0064): each request in words, then the window
 * as it was at the press. What it comes to stands first and larger; nothing is left out, and what can't be read is said.
 * What the website wrote stands by itself, marked as its words: it can call itself anything.
 */
export function HeldRequests({ approval }: { approval: Approval }) {
  const { sends = [], pageWords = [], refusedBefore } = approval;
  const id = useId();
  return (
    <>
      {sends.length > 0 && (
        <div role="group" aria-labelledby={`${id}-sends`} className="mt-3">
          <p id={`${id}-sends`} className="text-xs text-muted-foreground">
            {sends.length === 1 ? "What the page wants to send. It waits for you." : `The page wants to send ${sends.length} things. They wait for you, and go together or not at all.`}
          </p>
          {refusedBefore && (
            <p className="mt-2 flex items-center gap-1.5 text-[13px] font-medium text-destructive">
              <History className="size-3.5 shrink-0" aria-hidden /> {refusedBefore === "this" ? "You said no to this before." : "You said no to something on this site before."}
            </p>
          )}
          <Requests sends={sends} />
        </div>
      )}
      {sends.length > 0 && <WindowPicture approval={approval} />}
      {pageWords.length > 0 && (
        <figure aria-labelledby={`${id}-words`} className="mt-3 rounded-xl border border-dashed p-3">
          <figcaption id={`${id}-words`} className="flex items-center gap-1.5 text-xs font-medium">
            <Globe className="size-3.5 shrink-0" aria-hidden /> The website wrote this, not BotDesk
          </figcaption>
          {/* In type of its own, which nothing BotDesk says has. */}
          <dl className="mt-2 flex flex-col gap-2 text-xs">
            {pageWords.map(({ label, value }) => (
              <div key={label}>
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="mt-0.5 font-mono leading-relaxed break-words">“{value}”</dd>
              </div>
            ))}
          </dl>
        </figure>
      )}
    </>
  );
}

/** Once it's decided: the same requests, folded away, so you can still see what you said yes or no to. */
export function SettledRequests({ sends }: { sends: HeldRequest[] }) {
  return (
    <Collapsible className="mt-2">
      <CollapsibleTrigger className="tap-target group flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground">
        <ChevronRight className="size-3.5 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
        What the page wanted to send
      </CollapsibleTrigger>
      <CollapsibleContent><Requests sends={sends} /></CollapsibleContent>
    </Collapsible>
  );
}

function Requests({ sends }: { sends: HeldRequest[] }) {
  return (
    <ol className="mt-1.5 flex flex-col gap-2 text-[13px]">
      {sends.map((request, index) => <Request key={index} request={request} count={sends.length > 1 ? `${index + 1} of ${sends.length}` : undefined} />)}
    </ol>
  );
}

function Request({ request: { method, address, fields, unread, raw }, count }: { request: HeldRequest; count?: string }) {
  return (
    <li className="overflow-hidden rounded-xl bg-muted/60">
      <p className="flex items-baseline gap-2 border-b border-background px-3 py-2">
        <span className="min-w-0 break-all">
          To <span className="font-medium">{address.replace(/^\w+:\/\//, "")}</span> <span className="text-muted-foreground">({method})</span>
        </span>
        {count && <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">{count}</span>}
      </p>
      {fields.length > 0 && (
        <dl className="flex flex-col gap-1.5 px-3 py-2.5">
          {/* Two fields of a page can have the same name. */}
          {fields.toSorted((a, b) => place(a) - place(b)).map((field, index) => <Field key={index} field={field} />)}
        </dl>
      )}
      {unread && (
        <p className="flex gap-1.5 border-t border-background px-3 py-2 font-medium">
          <EyeOff className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {unread}
        </p>
      )}
      {raw && (
        <figure className="border-t border-background px-3 py-2">
          <figcaption className="text-xs text-muted-foreground">All of it, as the website wrote it</figcaption>
          <pre className="mt-1 max-h-60 overflow-auto font-mono text-xs leading-relaxed break-all whitespace-pre-wrap">{raw}</pre>
        </figure>
      )}
      {fields.length === 0 && !unread && <p className="px-3 py-2.5 text-muted-foreground">Nothing goes along with it.</p>}
    </li>
  );
}

function Field({ field }: { field: SentField }) {
  const { label, value, covered } = field;
  return (
    <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-baseline gap-3">
      <dt className="min-w-0 break-words text-muted-foreground">{label}</dt>
      <dd className={cn("min-w-0 break-words whitespace-pre-wrap", (covered || !value) && "text-muted-foreground", isMoney(field) && "font-semibold tabular-nums", isTotal(field) && "text-lg leading-tight font-semibold tabular-nums")}>
        {covered ? COVERED[covered] : value || "Empty"}
      </dd>
    </div>
  );
}
