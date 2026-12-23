"use client";

import { useEffect, useRef } from "react";
import type { Message, ReceiptPart as ReceiptPartData } from "@/data/types";
import { CheckingLine } from "@/features/receipts/checking-line";
import { ReceiptPart } from "@/features/receipts/receipt-part";
import { cn } from "@/lib/utils";
import { whenSeen } from "./when-seen";

/** The receipt only needs its message for "Ask to fix", which these never show. */
const MESSAGE: Message = { id: "site", threadId: "site", author: { type: "bot", id: "site" }, parts: [], createdAt: "2026-12-23T09:00:00Z" };

interface CheckInProps {
  receipt: ReceiptPartData;
  /** It comes in now: "Checking the work…", and then the receipt. */
  arriving?: boolean;
  /** Printed on paper that hangs off the desk, instead of a quiet line in the chat. */
  paper?: boolean;
}

/**
 * The app's own receipt (features/receipts), not a picture of one. How it arrives is CSS alone
 * (`.check-in`), so the page has it without a script and it keeps its place from the start. The
 * script only holds it back while it's below the screen, so the visitor sees it come in.
 */
export function CheckIn({ receipt, arriving = false, paper = false }: CheckInProps) {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current;
    if (!arriving || !el || el.getBoundingClientRect().top < window.innerHeight * 0.85) return;
    el.dataset.waiting = "";
    const stop = whenSeen(el, () => delete el.dataset.waiting);
    return () => {
      stop();
      delete el.dataset.waiting;
    };
  }, [arriving]);

  return (
    <div ref={box} className={cn("relative", arriving && "check-in", paper && "receipt-paper px-5 pt-4 pb-9 sm:px-7 sm:pt-5 sm:pb-11")}>
      {arriving && (
        <div aria-hidden className="check-in-wait absolute flex min-h-11 items-center opacity-0 sm:min-h-6">
          <CheckingLine state="checking" />
        </div>
      )}
      <ReceiptPart part={receipt} message={MESSAGE} />
    </div>
  );
}
