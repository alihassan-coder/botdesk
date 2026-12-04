import { ShieldAlert, ShieldCheck, ShieldEllipsis, ShieldOff } from "lucide-react";
import { Field, FieldContent, FieldDescription, FieldLabel, FieldTitle } from "@/components/ui/field";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import type { SecurityLevel } from "@/data/types";
import { looserThan } from "@/lib/security-ceiling";
import { cn } from "@/lib/utils";
import { SECURITY_LEVELS, securityLabel, type LevelLocks } from "./security-levels";

const ICON = { "read-only": ShieldCheck, "ask-before-acting": ShieldEllipsis, autonomous: ShieldAlert, "full-access": ShieldOff };

interface SecurityLevelPickerProps {
  value: SecurityLevel;
  onChange: (level: SecurityLevel) => void;
  disabled?: boolean;
  /** The organization's ceiling: levels above it can't be picked (ADR 0004). Leave out for no limit. */
  max?: SecurityLevel;
  /** Other levels this person can't pick here, each with the reason shown under it (ADR 0030). */
  locked?: LevelLocks;
  /** Names the group, and keeps ids unique when a page has two pickers. */
  label?: string;
}

/** Why `level` can't be picked, or undefined. The ceiling first: it's the organization's rule. */
function unavailableBecause(level: SecurityLevel, max: SecurityLevel | undefined, locked: LevelLocks | undefined) {
  if (max !== undefined && looserThan(level, max)) {
    const who = level === "full-access" ? "Only owners can allow Full access, in" : "Owners and admins can raise it in";
    return `Above your organization's highest level (${securityLabel(max)}). ${who} Settings → Security.`;
  }
  return locked?.[level];
}

/**
 * Four choice cards: how much the bot may do without asking you. A level that can't be picked
 * (above the organization's ceiling, or locked for this person) stays visible but unavailable,
 * saying why; a bot already above it keeps showing its own level, and can only move down.
 */
export function SecurityLevelPicker({ value, onChange, disabled, max, locked, label = "Security level" }: SecurityLevelPickerProps) {
  const idPrefix = label === "Security level" ? "security" : label.toLowerCase().replace(/\W+/g, "-");
  return (
    <RadioGroup value={value} onValueChange={(v) => onChange(v as SecurityLevel)} disabled={disabled} aria-label={label} className="gap-2">
      {SECURITY_LEVELS.map((level) => {
        const Icon = ICON[level.value];
        const reason = unavailableBecause(level.value, max, locked);
        const unavailable = reason !== undefined;
        const id = `${idPrefix}-${level.value}`;
        const risky = level.value === "full-access";
        return (
          <FieldLabel key={level.value} htmlFor={id}>
            <Field orientation="horizontal" data-disabled={unavailable || undefined}>
              <Icon className={cn("mt-0.5 size-4 shrink-0", risky ? "text-destructive" : "text-muted-foreground")} />
              <FieldContent>
                <FieldTitle>
                  {level.label}
                  {level.value === "ask-before-acting" && <span className="rounded-full bg-brand/10 px-1.5 text-[11px] text-brand">Recommended</span>}
                  {risky && <span className="rounded-full bg-destructive/10 px-1.5 text-[11px] text-destructive">Never asks</span>}
                </FieldTitle>
                <FieldDescription>{level.description}</FieldDescription>
                {unavailable && (
                  <FieldDescription id={`${id}-limit`} className="text-xs">
                    {reason}
                  </FieldDescription>
                )}
              </FieldContent>
              <RadioGroupItem value={level.value} id={id} disabled={unavailable} aria-describedby={unavailable ? `${id}-limit` : undefined} />
            </Field>
          </FieldLabel>
        );
      })}
    </RadioGroup>
  );
}
