import { useEffect, useId, useRef, useState } from "react";
import { Check, Laptop, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useApproval, useBot } from "@/data/store";
import type { Approval, RememberRule } from "@/data/types";
import { useNow } from "@/hooks/use-now";
import { explainReason, expiryLabel } from "@/lib/approval-text";
import { holdsNumberTooLong } from "@/lib/args-form";
import { cn } from "@/lib/utils";
import { PartCard } from "@/features/messages/part-card";
import { AlwaysAllow } from "./always-allow";
import { ApprovalDecision, useAlreadyDecidedText } from "./approval-decision";
import { ApprovalEditor } from "./approval-editor";
import { ApprovalRecord } from "./approval-record";
import { DenyForm } from "./deny-form";
import { HeldRequests, SettledRequests } from "./held-requests";
import { PromotionNote } from "./promotion-note";
import { RISK } from "./risk";
import { SecondOpinion } from "./second-opinion";

/**
 * A bot paused on a risky action. You see exactly what it wants to do and why it asked, then
 * choose: Approve, Deny (and say what was wrong, if you like), or Edit (change the details, then
 * approve). Nothing happens until you decide. Afterwards the bot may ask to do this by itself (ADR 0041).
 *
 * Focus follows the flow: Edit focuses the form's first field, Cancel returns to Edit (and Back to Deny), and your
 * decision moves focus to the decision line, which sits in a live region that stays mounted,
 * so the decision is announced whoever made it. If someone else decides while your edit is
 * open, the form closes, the card says your changes weren't used, and focus (if it was in the
 * form) moves to the decision line once.
 *
 * A tool on a member's computer asking (ADR 0033: `approval.desktop`) says which computer and tool,
 * and offers only Approve or Deny: its call can't be edited or always allowed. Nor can one be edited that holds a
 * number longer than a browser keeps: saving any edit would change it. What a page in the bot's browser there wants to
 * send is shown request by request (ADR 0064), and a no can say why.
 */
export function ApprovalCard({ approvalId }: { approvalId: string }) {
  const approval = useApproval(approvalId);
  const [isEditing, setIsEditing] = useState(false);
  const [isDenying, setIsDenying] = useState(false);
  /** Someone else decided while your edit was open: the form is gone, and the card says so. */
  const [editOverruled, setEditOverruled] = useState(false);
  const [deciding, setDeciding] = useState<"approve" | "deny" | null>(null);
  /** Always allow (ADR 0026): the rule to save with Approve, and why the API wouldn't. */
  const [remember, setRemember] = useState<RememberRule | null>(null);
  const [rememberError, setRememberError] = useState<string>();
  const botName = useBot(approval?.botId)?.name ?? "this bot";
  const editButton = useRef<HTMLButtonElement>(null);
  const denyButton = useRef<HTMLButtonElement>(null);
  const decisionLine = useRef<HTMLParagraphElement>(null);
  /** Where focus goes after the next render: back to Edit or Deny, or to the decision line. */
  const focusNext = useRef<"edit" | "deny" | "decision" | null>(null);
  const isPending = approval?.status === "pending";

  // Decided elsewhere while you were editing: close the edit (adjusting state while rendering,
  // so it happens once, on the render that sees the decision).
  if (isEditing && approval && !isPending) {
    setIsEditing(false);
    setEditOverruled(true);
  }

  useEffect(() => {
    // The form had focus and is gone: move it to the decision line, once. If you were somewhere
    // else, focus stays there.
    if (editOverruled && document.activeElement === document.body) decisionLine.current?.focus();
  }, [editOverruled]);

  useEffect(() => {
    const targets = { edit: editButton, deny: denyButton, decision: decisionLine };
    const target = focusNext.current && targets[focusNext.current].current;
    if (!target) return;
    focusNext.current = null;
    target.focus();
  });

  if (!approval) return null;
  const risk = RISK[approval.riskClass];

  const onDesktop = approval.desktop;
  const alwaysAllow = approval.alwaysAllow;
  const saving = alwaysAllow !== undefined && remember !== null;
  const tooLongToEdit = !onDesktop && holdsNumberTooLong(approval.args);
  const canEdit = !onDesktop && !tooLongToEdit;
  /** What a page wants to send comes first on its card: why it asked, and the warning every website brings, stand after it. */
  const isHeld = approval.sends !== undefined;
  /** Nobody can agree to what they can't see. */
  const isUnseen = approval.sends?.some(({ raw }) => raw !== undefined) ?? false;
  const why = approval.reason && <p className="mt-1 text-xs text-muted-foreground">{explainReason(approval.reason)}</p>;
  const canSayWhy = !onDesktop || /^local\..+\.browser\.\w+$/.test(approval.tool ?? "");

  async function decide(decision: "approve" | "deny", note?: string) {
    setDeciding(decision);
    setRememberError(undefined);
    const rule = decision === "approve" && saving ? remember : undefined;
    const result = await actions.decideApproval(approvalId, decision, undefined, rule, note);
    setDeciding(null);
    if (result.ok) focusNext.current = "decision";
    // A rule the API won't save: say why next to it; nothing was decided.
    else if (rule && result.reason === "invalid") setRememberError(result.error);
    else toast.error(result.error);
  }

  function changeRemember(next: RememberRule | null) {
    setRemember(next);
    setRememberError(undefined);
  }

  function closeEditor(decided: boolean) {
    focusNext.current = decided ? "decision" : "edit";
    setIsEditing(false);
  }

  function closeDeny() {
    focusNext.current = "deny";
    setIsDenying(false);
  }

  return (
    // The id lets a waiting line's "See what it asks" bring it into view and focus it (ADR 0040).
    <PartCard id={`approval-${approvalId}`} tabIndex={-1} className={isPending ? "border-brand/40 ring-4 ring-brand/5" : undefined} aria-label={`Approval: ${approval.title}`} role="group">
      <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <risk.icon className="size-3.5" /> {risk.label}
        {isPending && approval.expiresAt && <Expiry iso={approval.expiresAt} />}
      </div>
      <h3 className="font-medium">{approval.title}</h3>
      {onDesktop && (
        <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Laptop className="size-3.5 shrink-0" aria-hidden />
          On {onDesktop.name} · {onDesktop.agentName}
        </p>
      )}
      <p className="mt-0.5 text-muted-foreground">{approval.summary}</p>
      {!(isPending && isHeld) && why}
      {isPending && approval.tainted && !isHeld && <TaintWarning />}

      {/* Always mounted, so screen readers announce the decision when it arrives, yours or a teammate's. */}
      <div aria-live="polite" aria-atomic="true">
        {!isPending && (
          <>
            {editOverruled && <AlreadyDecided approval={approval} />}
            <ApprovalDecision approval={approval} ref={decisionLine} />
          </>
        )}
      </div>
      {/* Also beside the form: a warning may come while you edit, and one you've read stays. */}
      {isPending && <SecondOpinion opinion={approval.secondOpinion} />}
      {isEditing && isPending ? (
        <ApprovalEditor approval={approval} onClose={closeEditor} />
      ) : isPending ? (
        <>
          <PreviewFields approval={approval} />
          <FilledIn fields={approval.filled} />
          <HeldRequests approval={approval} />
          {isHeld && approval.tainted && <TaintWarning />}
          {isHeld && why}
          <ApprovalRecord approval={approval} />
          {alwaysAllow && !isDenying && (
            <AlwaysAllow
              offer={alwaysAllow}
              botName={botName}
              title={approval.title}
              computer={onDesktop?.name}
              remember={remember}
              onChange={changeRemember}
              error={rememberError}
              disabled={deciding !== null}
            />
          )}
          {isDenying ? (
            <DenyForm botName={botName} denying={deciding === "deny"} onDeny={(note) => void decide("deny", note)} onBack={closeDeny} />
          ) : (
            <div className="mt-3 flex flex-wrap gap-2">
              {isUnseen ? (
                <p className="basis-full text-[13px]">This card can&apos;t show all of what would be sent, so it can&apos;t be approved. If it&apos;s right, do it yourself in the bot&apos;s browser window.</p>
              ) : (
                <Button size="sm" className="max-sm:h-11" onClick={() => decide("approve")} disabled={deciding !== null}>
                  {deciding === "approve" ? <Spinner /> : <Check />} {saving ? "Approve and always allow" : "Approve"}
                </Button>
              )}
              {canEdit && (
                <Button ref={editButton} size="sm" variant="outline" className="max-sm:h-11" onClick={() => setIsEditing(true)} disabled={deciding !== null}>
                  Edit
                </Button>
              )}
              {/* A local agent's own question can't carry a reason back, so there Deny is one click. What it does in its browser can. */}
              <Button ref={denyButton} size="sm" variant="ghost" className="max-sm:h-11" onClick={() => (canSayWhy ? setIsDenying(true) : void decide("deny"))} disabled={deciding !== null}>
                {deciding === "deny" && <Spinner />} Deny
              </Button>
              {tooLongToEdit && <p className="basis-full text-xs text-muted-foreground">It holds a number too long to edit here: it would change. Approve or deny it as it is.</p>}
            </div>
          )}
        </>
      ) : null}
      {!isPending && approval.note && <p className="mt-1 text-xs break-words text-muted-foreground">{approval.status === "expired" ? approval.note : `Said: ${approval.note}`}</p>}
      {!isPending && approval.sends && <SettledRequests sends={approval.sends} />}
      {!isPending && approval.promotion && <PromotionNote promotion={approval.promotion} className="mt-3 border-t pt-3" />}
    </PartCard>
  );
}

/** Someone else decided while your edit was open: say who, rather than just dropping the form. */
function AlreadyDecided({ approval }: { approval: Approval }) {
  const text = useAlreadyDecidedText(approval);
  if (!text) return null;
  return <p className="mt-3 rounded-xl bg-muted/60 p-3 text-[13px]">{text}</p>;
}

/** The command a cloud computer would run (`computer.run`), in full: that's what's being approved (ADR 0020 §4). */
function commandOf(approval: Approval): string | undefined {
  const command = approval.args?.command;
  return approval.tool === "computer.run" && typeof command === "string" ? command : undefined;
}

/** The exact action: To, Subject, Body… Long values keep their line breaks. A command is shown whole, in mono. */
function PreviewFields({ approval }: { approval: Approval }) {
  const command = commandOf(approval);
  const captionId = useId();
  // Of what a page wants to send, the title and the line below it say these already.
  const isSaid = (label: string) => (command !== undefined && label === "Command") || (approval.sends !== undefined && ["Site", "Action", "Address"].includes(label));
  const preview = approval.preview.filter((field) => !isSaid(field.label));
  return (
    <>
      {command !== undefined && (
        <figure aria-labelledby={captionId} className="mt-3 flex flex-col gap-1">
          <figcaption id={captionId} className="text-xs text-muted-foreground">Command</figcaption>
          <pre className="overflow-x-auto rounded-xl bg-muted/60 p-3 font-mono text-[12px] leading-relaxed whitespace-pre-wrap break-all">
            <span aria-hidden className="text-muted-foreground select-none">$ </span>{command}
          </pre>
        </figure>
      )}
      <PreviewRows preview={preview} />
    </>
  );
}

/** What the bot fills in on a page in its browser (ADR 0058), whole: one card for the whole form. */
function FilledIn({ fields }: { fields: Approval["filled"] }) {
  const captionId = useId();
  if (!fields) return null;
  return (
    <div role="group" aria-labelledby={captionId} className="mt-3">
      <p id={captionId} className="text-xs text-muted-foreground">What it fills in</p>
      <PreviewRows preview={fields} className="mt-1" />
    </div>
  );
}

function PreviewRows({ preview, className }: { preview: Approval["preview"]; className?: string }) {
  if (preview.length === 0) return null;
  return (
    <dl className={cn("mt-3 flex flex-col gap-2 rounded-xl bg-muted/60 p-3 text-[13px]", className)}>
      {preview.map((field, index) => (
        // Two fields of a page can have the same name.
        <div key={index} className="grid gap-0.5 sm:grid-cols-[72px_1fr] sm:gap-3">
          <dt className="min-w-0 break-words text-muted-foreground">{field.label}</dt>
          <dd className="min-w-0 break-words whitespace-pre-wrap">{field.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The run read text from outside (an email, a web page), which can try to steer a bot. */
function TaintWarning() {
  return (
    <Alert className="mt-3 border-working/40 bg-working/5">
      <ShieldAlert />
      <AlertTitle>This bot read outside content first</AlertTitle>
      <AlertDescription>Text from an email or web page can try to trick a bot. Check the details before you approve.</AlertDescription>
    </Alert>
  );
}

/** "Expires in 3 days", worked out in the browser only. */
function Expiry({ iso }: { iso: string }) {
  const now = useNow();
  if (now === null) return null;
  return <span className="ml-auto font-normal text-muted-foreground">{expiryLabel(iso, now)}</span>;
}
