import Link from "next/link";
import { Check, Minus, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ReceiptState } from "@/data/types";
import { receiptLine } from "@/features/receipts/receipt-line";
import { cn } from "@/lib/utils";
import { CTA } from "./cta";
import { LINKS } from "./links";
import { OnlineStop } from "./online-stop";
import { PAGE_RECEIPT, proofLink, type PageClaim } from "./page-receipt";
import { TryDemoButton } from "./try-demo-button";
import { YourBotDesk } from "./your-bot-desk";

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

/**
 * The page closes by doing what it says: a receipt for its own claims, printed like the one in the
 * hero, with the way in beside it. The paper is longer than the field and hangs over the footer.
 */
export function CloseSection() {
  return (
    <section aria-labelledby="close-title" className="site-field relative z-1">
      <div className="mx-auto grid max-w-[1200px] gap-x-12 px-4 pt-20 sm:px-8 sm:pt-28 lg:grid-cols-2">
        <div className="max-sm:px-2 lg:sticky lg:top-24 lg:self-start lg:pb-28">
          <h2 id="close-title" className="site-display">
            This page shows its work, too
            <OnlineStop />
          </h2>
          <p className="site-lead mt-6 max-w-[34rem] text-(--site-field-muted)">
            Before this site goes out, a test looks these claims up in BotDesk&apos;s own code. If one isn&apos;t true any more, the
            site stays where it is.
          </p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <TryDemoButton className={CTA.onField.primary} />
            <Button asChild variant="outline" className={CTA.onField.secondary}>
              <Link href={LINKS.signUp}>Create an account</Link>
            </Button>
          </div>
        </div>
        <div className="mx-auto -mb-10 w-full max-w-[33rem] pt-10 sm:-mb-16 lg:mr-0 lg:pt-0">
          <YourBotDesk>
            <p className="text-xl leading-snug font-semibold tracking-tight">{SUMMARY}</p>
            <ul
              aria-label="What this page says and how it was checked"
              className="mt-5 divide-y divide-dashed divide-(--receipt-ink)/25 border-y border-dashed border-(--receipt-ink)/25"
            >
              {PAGE_RECEIPT.map((claim) => (
                <Claim key={claim.title} claim={claim} />
              ))}
            </ul>
          </YourBotDesk>
        </div>
      </div>
    </section>
  );
}

function Claim({ claim: { state, title, detail, proof } }: { claim: PageClaim }) {
  const { icon: Icon, color, says } = LOOK[state]!;
  return (
    <li className="flex gap-3.5 py-4">
      <Icon className={cn("mt-0.5 size-5 shrink-0", color)} aria-hidden />
      <div className="min-w-0">
        <p className="text-[17px] leading-snug font-semibold">
          <span className="sr-only">{says}</span>
          {proof ? (
            <a href={proofLink(proof.file)} className="underline decoration-1 underline-offset-4 hover:no-underline">
              {title}
            </a>
          ) : (
            title
          )}
        </p>
        <p className="mt-0.5 text-[16px] leading-normal text-pretty text-muted-foreground">{detail}</p>
      </div>
    </li>
  );
}
