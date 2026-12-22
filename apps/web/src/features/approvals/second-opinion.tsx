import { TriangleAlert } from "lucide-react";
import type { Approval } from "@/data/types";

/**
 * Another AI held this action against what was asked, and they don't fit (ADR 0041). It only warns: the
 * buttons stay as they are, and nothing found or still looking shows nothing. The live region is always
 * there, so a warning that arrives while you read the card is announced.
 */
export function SecondOpinion({ opinion }: { opinion: Approval["secondOpinion"] }) {
  return (
    <div aria-live="polite">
      {opinion && (
        <p className="mt-3 flex items-start gap-2 rounded-md border border-working/40 bg-working/10 px-3 py-2 text-sm text-pretty wrap-anywhere">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-working" aria-hidden />
          <span><span className="font-medium">Second opinion from {opinion.checker}:</span> {opinion.sentence}.</span>
        </p>
      )}
    </div>
  );
}
