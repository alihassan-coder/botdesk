import type { Ref } from "react";
import { Check, Send, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Decision } from "./use-handoff-timeline";

interface SceneApprovalCardProps {
  shown: boolean;
  decision: Decision;
  onDecide: (decision: "approved" | "denied") => void;
  /** The decision line, focused after you decide (the buttons it replaces are gone). */
  decisionRef: Ref<HTMLParagraphElement>;
}

/**
 * The approval card from the app's chat, small: Inbox Manager stopped before sending an email.
 * Hidden (and unreachable by keyboard) until the scene gets to it.
 */
export function SceneApprovalCard({ shown, decision, onDecide, decisionRef }: SceneApprovalCardProps) {
  return (
    <div
      data-anchor="card"
      data-shown={shown || undefined}
      inert={!shown}
      aria-hidden={!shown || undefined}
      role="group"
      aria-label="Approval: Send reply to Vicky (Globex)"
      className="scene-arrive w-full max-w-[400px] rounded-2xl border border-brand/40 bg-card p-4 font-sans text-sm text-card-foreground shadow-[0_12px_32px_-16px_rgb(14_14_20/0.35)] ring-4 ring-brand/5"
    >
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <Send className="size-3.5" aria-hidden /> Sends outside your org
      </p>
      <p className="font-medium">Send reply to Vicky (Globex)</p>
      <p className="mt-0.5 text-muted-foreground">Confirms the Thursday call and attaches the pricing sheet.</p>

      {/* Always mounted, so the decision is announced when it arrives. */}
      <div aria-live="polite" aria-atomic="true">
        {decision && (
          <p ref={decisionRef} tabIndex={-1} className="mt-3 flex items-center gap-1.5 rounded-xl bg-muted/70 px-3 py-2 outline-none">
            {decision === "approved" ? (
              <>
                <Check className="size-4 text-success" aria-hidden /> Approved by you. Inbox Manager sent the reply.
              </>
            ) : (
              <>
                <X className="size-4 text-muted-foreground" aria-hidden /> Denied by you. Nothing was sent.
              </>
            )}
          </p>
        )}
      </div>
      {!decision && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="lg" className="site-press tap-target" onClick={() => onDecide("approved")}>
            <Check /> Approve
          </Button>
          <Button size="lg" variant="ghost" className="site-press tap-target" onClick={() => onDecide("denied")}>
            Deny
          </Button>
        </div>
      )}
    </div>
  );
}
