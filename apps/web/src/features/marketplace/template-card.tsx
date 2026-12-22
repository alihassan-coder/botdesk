import { MessageSquareQuote } from "lucide-react";
import { Button } from "@/components/ui/button";
import { strictestLevel } from "@/lib/security-level";
import { templateNeeds, type TemplateSurroundings } from "@/lib/template-needs";
import { useOrg } from "@/data/store";
import type { Template } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { securityLabel } from "@/features/bots/security-levels";
import { TemplateReadiness } from "./template-readiness";

/**
 * One ready-made bot: who it is, what it does, something to ask it, whether it can start right now, and
 * Hire. A template that needs more care than your organization's default says the level its bot starts at.
 */
export function TemplateCard({
  template,
  around,
  onHire,
  hiring = false,
  disabled = false,
}: {
  template: Template;
  /** What this member's bots have to work with; undefined while it loads. */
  around: TemplateSurroundings | undefined;
  onHire: () => void;
  hiring?: boolean;
  disabled?: boolean;
}) {
  const orgDefault = useOrg().defaultSecurityLevel;
  const startsAt = strictestLevel(template.securityLevel, orgDefault);

  return (
    <article aria-label={template.name} className="flex flex-col gap-4 rounded-2xl border bg-card p-5">
      <div className="flex items-center gap-3">
        <BotAvatar name={template.name} color={template.avatarColor} size="lg" />
        <div className="min-w-0 flex-1">
          <h3 className="truncate font-semibold tracking-tight">{template.name}</h3>
          <p className="text-sm text-muted-foreground">{template.role}</p>
        </div>
        <Button onClick={onHire} disabled={disabled} aria-label={`Hire ${template.name}`}>
          {hiring ? "Hiring…" : "Hire"}
        </Button>
      </div>

      <p className="text-sm leading-relaxed text-pretty">{template.description}</p>

      {template.firstMessage && (
        <p className="flex flex-1 gap-2 rounded-xl bg-muted/60 px-3 py-2.5 text-[13px] leading-relaxed text-pretty text-muted-foreground">
          <MessageSquareQuote className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span><span className="sr-only">Something to ask it: </span>{template.firstMessage}</span>
        </p>
      )}

      <div className="flex min-h-5 flex-col gap-1">
        {around && <TemplateReadiness template={template} needs={templateNeeds(template, around)} />}
        {startsAt !== orgDefault && <p className="pl-5.5 text-xs text-muted-foreground">Starts at {securityLabel(startsAt)}</p>}
      </div>
    </article>
  );
}
