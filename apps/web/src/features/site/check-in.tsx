"use client";

import { useEffect, useRef } from "react";
import type { Message, ReceiptPart as ReceiptPartData } from "@/data/types";
import { CheckingLine } from "@/features/receipts/checking-line";
import { ReceiptPart } from "@/features/receipts/receipt-part";
import { cn } from "@/lib/utils";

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
 * script only holds it back while it's below the screen, so the visitor sees it come in. It watches
 * the box around the paper: the paper itself is cut short while it waits, so it would never count as seen.
 */
export function CheckIn({ receipt, arriving = false, paper = false }: CheckInProps) {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current;
    if (!arriving || !el || typeof IntersectionObserver !== "function") return;
    if (el.getBoundingClientRect().top < window.innerHeight * 0.85) return;
    el.dataset.waiting = "";
    const go = () => {
      observer.disconnect();
      delete el.dataset.waiting;
    };
    const observer = new IntersectionObserver(([entry]) => entry.isIntersecting && go(), { rootMargin: "0px 0px -15% 0px" });
    observer.observe(el);
    return go;
  }, [arriving]);

  return (
    <div ref={box} className={cn(arriving && "check-in")}>
      <div className={cn("relative", paper && "receipt-paper px-5 pt-4 pb-9 sm:px-7 sm:pt-5 sm:pb-11")}>
        {arriving && (
          <div aria-hidden className="check-in-wait absolute flex min-h-11 items-center opacity-0 sm:min-h-6">
            <CheckingLine state="checking" />
          </div>
        )}
        <ReceiptPart part={receipt} message={MESSAGE} />
      </div>
    </div>
  );
}
