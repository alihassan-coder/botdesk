import type { Ref } from "react";
import { Check, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { RISK } from "@/features/approvals/risk";
import { JOBS, type HandoffJob } from "./handoff-jobs";
import type { Decision } from "./use-handoff-timeline";

interface SceneApprovalCardProps {
  /** The job on stage; its third teammate is the one waiting on you. */
  job: HandoffJob;
  shown: boolean;
  decision: Decision;
  onDecide: (decision: "approved" | "denied") => void;
  /** The decision line, focused after you decide (the buttons it replaces are gone). */
  decisionRef: Ref<HTMLParagraphElement>;
}

/**
 * The approval card from the app's chat, small: a teammate stopped before a risky step.
 * Hidden (and unreachable by keyboard) until the scene gets to it. The other jobs' cards sit
 * unseen in the same place, so the place is as tall as the tallest card and picking another
 * job never moves what's below; the card itself fits its own words.
 */
export function SceneApprovalCard({ job, ...props }: SceneApprovalCardProps) {
  return (
    <div className="grid">
      {JOBS.map((each) => (
        <Card key={each.id} job={each} {...props} ghost={each.id !== job.id} />
      ))}
    </div>
  );
}

function Card({ job, shown, decision, onDecide, decisionRef, ghost }: SceneApprovalCardProps & { ghost: boolean }) {
  const { approval } = job;
  const { label, icon: Icon } = RISK[approval.risk];
  const decided = ghost ? null : decision;
  return (
    <div
      data-anchor={ghost ? undefined : "card"}
      data-shown={(!ghost && shown) || undefined}
      inert={ghost || !shown}
      aria-hidden={ghost || !shown || undefined}
      role={ghost ? undefined : "group"}
      aria-label={ghost ? undefined : `Approval: ${approval.title}`}
      style={ghost ? { visibility: "hidden" } : undefined}
      className={cn(
        "scene-arrive w-full max-w-[400px] rounded-2xl border border-brand/40 bg-card p-4 font-sans text-sm text-card-foreground shadow-[0_12px_32px_-16px_rgb(14_14_20/0.35)] ring-4 ring-brand/5",
        // Narrow, it hangs from the line above it; wide, it sits level with the bottom row.
        "[grid-area:1/1] self-start @min-[760px]/scene:self-end",
      )}
    >
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <Icon className="size-3.5" aria-hidden /> {label}
      </p>
      <p className="font-medium">{approval.title}</p>
      <p className="mt-0.5 text-muted-foreground">{approval.detail}</p>

      {/* Always mounted, so the decision is announced when it arrives. */}
      <div aria-live={ghost ? undefined : "polite"} aria-atomic={ghost ? undefined : true}>
        {decided && (
          <p ref={decisionRef} tabIndex={-1} className="mt-3 flex items-center gap-1.5 rounded-xl bg-muted/70 px-3 py-2 outline-none">
            {decided === "approved" ? (
              <>
                <Check className="size-4 shrink-0 text-success" aria-hidden /> {approval.approved}
              </>
            ) : (
              <>
                <X className="size-4 shrink-0 text-muted-foreground" aria-hidden /> {approval.denied}
              </>
            )}
          </p>
        )}
      </div>
      {!decided && (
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
