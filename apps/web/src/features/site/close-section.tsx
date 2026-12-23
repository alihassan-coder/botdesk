import Link from "next/link";
import { PALETTE } from "@botdesk/characters";
import { Check, Minus, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ReceiptState } from "@/data/types";
import { receiptLine } from "@/features/receipts/receipt-line";
import { cn } from "@/lib/utils";
import { CTA } from "./cta";
import { Desk } from "./desk";
import { LINKS } from "./links";
import { OnlineStop } from "./online-stop";
import { PAGE_RECEIPT, proofLink, type PageClaim } from "./page-receipt";
import { TryDemoButton } from "./try-demo-button";

/* The receipt's own icons and words (features/receipts/receipt-part.tsx), drawn bigger. */
const LOOK: Partial<Record<ReceiptState, { icon: typeof Check; color: string; says: string }>> = {
  not_confirmed: { icon: TriangleAlert, color: "text-working", says: "Not confirmed: " },
  confirmed: { icon: Check, color: "text-success", says: "Confirmed: " },
  unchecked: { icon: Minus, color: "text-muted-foreground", says: "Can't be checked: " },
};

const SUMMARY = receiptLine({
  type: "receipt",
  checker: null,
  note: null,
  disagreement: false,
  rows: PAGE_RECEIPT.map(({ state, title, detail }) => ({ state, title, detail, link: null, by: "botdesk", count: 1, ask: null })),
});

/** The page closes by doing what it says: a receipt for its own claims, then the way in once more. */
export function CloseSection() {
  return (
    <section aria-labelledby="close-title" className="site-field">
      <div className="mx-auto max-w-[1200px] px-4 py-20 sm:px-8 sm:py-28">
        <Desk
          className="desk-hero"
          beside={
            <div className="max-w-[44rem] pb-10 max-sm:px-2 lg:pb-14">
              <h2 id="close-title" className="site-display">
                This page shows its work, too
                <OnlineStop />
              </h2>
              <p className="site-lead mt-6 max-w-[46ch] text-(--site-field-muted)">
                Before this site goes out, a test looks these claims up in BotDesk&apos;s own code. If one isn&apos;t true any more,
                the site stays where it is.
              </p>
            </div>
          }
          bots={[{ bot: { name: "Your bot", role: "", shape: "pebble", color: PALETTE.snow.hex }, mood: "ready" }]}
          botsClassName="[--desk-bot:8rem] sm:[--desk-bot:12rem] lg:[--desk-bot:15rem]"
          panelClassName="px-5 pt-10 pb-6 sm:px-10 sm:pt-12 sm:pb-10"
        >
          <p className="text-base text-muted-foreground">{SUMMARY}</p>
          <ul aria-label="What this page says and how it was checked" className="mt-6 grid gap-x-12 gap-y-7 md:grid-cols-2">
            {PAGE_RECEIPT.map((claim) => (
              <Claim key={claim.title} claim={claim} />
            ))}
          </ul>
        </Desk>
        <div className="mt-10 flex flex-col gap-3 max-sm:px-2 sm:flex-row">
          <TryDemoButton className={CTA.onField.primary} />
          <Button asChild variant="outline" className={CTA.onField.secondary}>
            <Link href={LINKS.signUp}>Create an account</Link>
          </Button>
        </div>
      </div>
    </section>
  );
}

function Claim({ claim: { state, title, detail, proof } }: { claim: PageClaim }) {
  const { icon: Icon, color, says } = LOOK[state]!;
  return (
    <li className="flex gap-3">
      <Icon className={cn("mt-1 size-5 shrink-0", color)} aria-hidden />
      <div className="min-w-0">
        <p className="text-lg leading-snug font-semibold">
          <span className="sr-only">{says}</span>
          {proof ? (
            <a href={proofLink(proof.file)} className="underline decoration-1 underline-offset-4 hover:no-underline">
              {title}
            </a>
          ) : (
            title
          )}
        </p>
        <p className="mt-1 text-base leading-normal text-pretty text-muted-foreground">{detail}</p>
      </div>
    </li>
  );
}
