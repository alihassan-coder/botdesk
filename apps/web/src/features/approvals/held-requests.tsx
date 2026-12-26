import { useId, useState } from "react";
import { EyeOff } from "lucide-react";
import { useApprovalPictureUrl } from "@/data/store";
import type { Approval, HeldRequest } from "@/data/types";
import { cn } from "@/lib/utils";

const COVERED = { private: "Not shown: a password, card or code", typed: "Not shown: typed in the window by a person" };

/**
 * What a page in the bot's browser wants to send, held until you decide (ADR 0064): the window as it was at the press,
 * then each request in words. What can't be read is said. What the website wrote stands by itself, marked as its
 * words: it can call itself anything.
 */
export function HeldRequests({ approval }: { approval: Approval }) {
  const { sends = [], pageWords = [] } = approval;
  const id = useId();
  return (
    <>
      {sends.length > 0 && <Picture approval={approval} />}
      {sends.length > 0 && (
        <div role="group" aria-labelledby={`${id}-sends`} className="mt-3">
          <p id={`${id}-sends`} className="text-xs text-muted-foreground">
            {sends.length === 1 ? "What the page wants to send. It waits for you." : `The ${sends.length} things the page wants to send. They wait for you, and go together or not at all.`}
          </p>
          <ul className="mt-1 divide-y rounded-xl bg-muted/60 text-[13px]">
            {sends.map((request, index) => <Request key={index} request={request} />)}
          </ul>
        </div>
      )}
      {pageWords.length > 0 && (
        <figure aria-labelledby={`${id}-words`} className="mt-3">
          <figcaption id={`${id}-words`} className="text-xs text-muted-foreground">The website wrote this, not BotDesk</figcaption>
          <dl className="mt-1 flex flex-col gap-1 border-l-2 pl-3 text-[13px] text-muted-foreground">
            {pageWords.map(({ label, value }) => (
              <div key={label}>
                <dt className="inline">{label}: </dt>
                <dd className="inline break-words">“{value}”</dd>
              </div>
            ))}
          </dl>
        </figure>
      )}
    </>
  );
}

function Request({ request: { method, address, fields, unread } }: { request: HeldRequest }) {
  return (
    <li className="flex flex-col gap-2 p-3">
      <p className="font-medium break-all">
        {address.replace(/^\w+:\/\//, "")} <span className="font-normal text-muted-foreground">({method})</span>
      </p>
      {fields.length > 0 && (
        <dl className="flex flex-col gap-2">
          {fields.map(({ label, value, covered }, index) => (
            // Two fields of a page can have the same name.
            <div key={index} className="grid gap-0.5 sm:grid-cols-[104px_1fr] sm:gap-3">
              <dt className="min-w-0 break-words text-muted-foreground">{label}</dt>
              <dd className={cn("min-w-0 break-words whitespace-pre-wrap", (covered || !value) && "text-muted-foreground")}>{covered ? COVERED[covered] : value || "Empty"}</dd>
            </div>
          ))}
        </dl>
      )}
      {unread && (
        <p className="flex gap-1.5">
          <EyeOff className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {unread}
        </p>
      )}
      {fields.length === 0 && !unread && <p className="text-muted-foreground">Nothing goes along with it.</p>}
    </li>
  );
}

/** Only whoever may decide gets it from the API: for anyone else, and once it's gone, a line says so. */
function Picture({ approval }: { approval: Approval }) {
  const url = useApprovalPictureUrl(approval.id);
  const [broken, setBroken] = useState(false);
  if (!approval.hasPicture) return <p className="mt-3 text-xs text-muted-foreground">There&apos;s no picture of the window this time.</p>;
  if (!url || broken) return <p className="mt-3 text-xs text-muted-foreground">Only the person whose computer it is can see the picture of the window.</p>;
  return (
    <figure className="mt-3">
      <a href={url} target="_blank" rel="noreferrer" className="block overflow-hidden rounded-xl border outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        {/* eslint-disable-next-line @next/next/no-img-element -- the API's bytes need the session cookie; next/image would fetch them without it */}
        <img src={url} alt="The browser window when it was pressed. Open it larger." decoding="async" onError={() => setBroken(true)} className="max-h-80 w-full bg-muted/40 object-contain object-top" />
      </a>
      <figcaption className="mt-1 text-xs text-muted-foreground">BotDesk took this right before the press, and outlined what was pressed.</figcaption>
    </figure>
  );
}
