import type { Message, ReceiptPart as ReceiptPartData } from "@/data/types";
import { CheckingLine } from "@/features/receipts/checking-line";
import { ReceiptPart } from "@/features/receipts/receipt-part";
import { cn } from "@/lib/utils";

/** The receipt only needs its message for "Ask to fix", which these never show. */
const MESSAGE: Message = { id: "site", threadId: "site", author: { type: "bot", id: "site" }, parts: [], createdAt: "2026-12-23T09:00:00Z" };

/**
 * The app's own receipt (features/receipts), not a picture of one. `arriving`: "Checking the work…"
 * first, then the receipt, line by line. That's CSS alone (`.check-in`), so it needs no script, holds
 * its place from the start, and with reduced motion the receipt is simply there.
 */
export function CheckIn({ receipt, arriving = false }: { receipt: ReceiptPartData; arriving?: boolean }) {
  return (
    <div className={cn("relative", arriving && "check-in")}>
      {arriving && (
        <div aria-hidden className="check-in-wait absolute inset-x-0 top-0 opacity-0">
          <CheckingLine state="checking" />
        </div>
      )}
      <ReceiptPart part={receipt} message={MESSAGE} />
    </div>
  );
}
