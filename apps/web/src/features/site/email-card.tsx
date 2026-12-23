import type { Ref } from "react";
import { Check, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RISK } from "@/features/approvals/risk";
import { PartCard } from "@/features/messages/part-card";
import { cn } from "@/lib/utils";
import { EMAIL, type Decision } from "./job-story";

interface EmailCardProps {
  decision: Decision;
  onDecide: (decision: "approved" | "denied") => void;
  /** The line that takes the buttons' place, so it can be focused. */
  decisionRef: Ref<HTMLParagraphElement>;
}

/** The app's approval card (features/approvals/approval-card.tsx) for the sample email, without its store. */
export function EmailCard({ decision, onDecide, decisionRef }: EmailCardProps) {
  const { label, icon: Icon } = RISK["external-send"];
  return (
    <PartCard role="group" aria-label={`Approval: ${EMAIL.title}`} className={cn("p-4", !decision && "border-brand/40 ring-4 ring-brand/5")}>
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <Icon className="size-3.5" aria-hidden /> {label}
      </p>
      <p className="font-medium">{EMAIL.title}</p>
      <p className="mt-1 text-pretty text-muted-foreground">{EMAIL.body}</p>
      {/* Both take the same room, so deciding never moves what's below. */}
      <div className="mt-3 grid items-center">
        {decision && (
          <p ref={decisionRef} tabIndex={-1} className="flex items-center gap-1.5 [grid-area:1/1] outline-none">
            {decision === "approved" ? <Check className="size-4 text-success" aria-hidden /> : <X className="size-4 text-muted-foreground" aria-hidden />}
            {decision === "approved" ? "Approved by you" : "Denied by you. Nothing was sent."}
          </p>
        )}
        <div className={cn("flex gap-2 [grid-area:1/1]", decision && "invisible")} inert={decision !== null}>
          <Button className="site-press tap-target" onClick={() => onDecide("approved")}>
            <Check /> Approve
          </Button>
          <Button variant="ghost" className="site-press tap-target" onClick={() => onDecide("denied")}>
            Deny
          </Button>
        </div>
      </div>
    </PartCard>
  );
}
