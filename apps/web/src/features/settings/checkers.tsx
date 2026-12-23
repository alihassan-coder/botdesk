import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field, FieldContent, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { actions, useAuthStatus, useCheckers, useOrg } from "@/data/store";
import type { Checker } from "@/data/types";

/**
 * Settings → Models & keys: which other companies' AIs may read bots' work to check it (ADR 0041).
 * Owners and admins switch them; members see who may.
 */
export function CheckersSetting({ canManage }: { canManage: boolean }) {
  const { status, checkers } = useCheckers();
  const authStatus = useAuthStatus();
  const orgId = useOrg().id;

  useEffect(() => {
    if (authStatus === "signed-in") void actions.loadCheckers();
  }, [authStatus, orgId]);

  if (!checkers) {
    return status === "error" ? (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-sm">
        <p>This didn&apos;t load.</p>
        <Button variant="outline" size="sm" onClick={() => void actions.loadCheckers()}>Try again</Button>
      </div>
    ) : (
      <Skeleton className="h-16 max-w-md rounded-2xl" aria-label="Loading who may check" />
    );
  }
  if (checkers.length === 0) {
    return (
      <p className="rounded-2xl border border-dashed p-4 text-sm text-pretty text-muted-foreground">
        Nobody yet. Add a key from Anthropic, OpenAI, Google Gemini, OpenRouter or Groq, and its AI can look over what your bots do.
      </p>
    );
  }
  return (
    <div className="flex max-w-md flex-col gap-5">
      {checkers.map((checker) => <CheckerSwitch key={checker.reader} checker={checker} canManage={canManage} />)}
    </div>
  );
}

function howItLooks({ model, onMembersKeys }: Checker): string {
  if (model) return `Looks with ${model}.`;
  if (onMembersKeys) return "Looks only at work for members who added their own key for it.";
  return "There's no key for it now, so it doesn't look.";
}

function CheckerSwitch({ checker, canManage }: { checker: Checker; canManage: boolean }) {
  const [saving, setSaving] = useState(false);
  const id = `checker-${checker.reader.replace("/", "-")}`;
  const name = checker.name ? `${checker.name} (${checker.company})` : checker.company;

  const change = async (allowed: boolean) => {
    setSaving(true);
    const result = await actions.answerChecker(checker.reader, allowed);
    setSaving(false);
    if (result.ok) toast.success(allowed ? `${name} may check now` : `${name} doesn't check any more`);
    else toast.error(result.error);
  };

  return (
    <Field orientation="horizontal">
      <FieldContent>
        <FieldLabel htmlFor={id}>{name}</FieldLabel>
        <FieldDescription>{howItLooks(checker)}</FieldDescription>
      </FieldContent>
      <Switch id={id} checked={checker.allowed} disabled={saving || !canManage} onCheckedChange={(next) => void change(next)} />
    </Field>
  );
}
