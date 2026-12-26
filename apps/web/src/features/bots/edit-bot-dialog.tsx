import { useState, useTransition } from "react";
import { toast } from "sonner";
import { Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FieldContent, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { actions, useCurrentUser, useOrg, type NewBotInput } from "@/data/store";
import type { Bot } from "@/data/types";
import { BrowserOnComputer } from "./browser-on-computer";
import { CarryOnChoice } from "./carry-on-choice";
import { ColorPicker } from "./color-picker";
import { ComputerChoice } from "./computer-choice";
import { ModelPicker } from "./model-picker";
import { SecurityLevelPicker } from "./security-level-picker";
import { botLevelLocks } from "./security-levels";

type Editable = Omit<NewBotInput, "computerMode">;

/** One limit per task: a whole number up to `max`; empty means the server's (sent as 0). */
function LimitInput({ id, label, max, value, readOnly, onChange }: {
  id: string; label: string; max: number; value: number; readOnly: boolean; onChange: (n: number) => void;
}) {
  return (
    <Field className="max-w-32">
      <FieldLabel htmlFor={id} className="font-normal text-muted-foreground">{label}</FieldLabel>
      <Input id={id} type="number" inputMode="numeric" min={1} max={max} step={1} placeholder="Default"
        value={value || ""} readOnly={readOnly} aria-describedby="edit-bot-limits-hint"
        onChange={(e) => onChange(e.target.value === "" ? 0 : Math.min(max, Math.max(1, Math.round(Number(e.target.value)))))} />
    </Field>
  );
}

/** "Edit" in a bot's details: change who it is, how it works and what it may do. */
export function EditBotDialog({ bot }: { bot: Bot }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm"><Pencil /> Edit</Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit {bot.name}</DialogTitle>
          <DialogDescription>Changes apply to its next task.</DialogDescription>
        </DialogHeader>
        {/* Mounted only while open, so the form starts from the bot's current values each time. */}
        <EditBotForm bot={bot} onDone={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

function EditBotForm({ bot, onDone }: { bot: Bot; onDone: () => void }) {
  const [draft, setDraft] = useState<Editable>(() => ({
    name: bot.name, role: bot.role, description: bot.description, avatarColor: bot.avatarColor, instructions: bot.instructions,
    modelId: bot.modelId, backupModelId: bot.backupModelId ?? "", securityLevel: bot.securityLevel, monthlyBudgetUsd: bot.monthlyBudgetUsd, memoryEnabled: bot.memoryEnabled, checksEnabled: bot.checksEnabled ?? true, carriesOn: bot.carriesOn ?? true,
    maxSteps: bot.maxSteps ?? 0, maxMinutes: bot.maxMinutes ?? 0,
    computer: bot.computer, browserOnComputer: bot.browserOnComputer,
  }));
  const [error, setError] = useState("");
  const [saving, startSaving] = useTransition();
  const role = useCurrentUser().role;
  const canChangeBudget = role !== "member";
  const ceiling = useOrg().maxSecurityLevel;
  const update = <K extends keyof Editable>(key: K, value: Editable[K]) => {
    setDraft((d) => ({ ...d, [key]: value }));
    setError("");
  };
  const nameMissing = !draft.name.trim();

  const save = () =>
    startSaving(async () => {
      // The computer and its browser go only when they changed: a cloud bot whose organization lost its key can still be edited.
      const { computer, browserOnComputer, ...rest } = draft;
      const patch = {
        ...rest, name: draft.name.trim(), role: draft.role.trim(), ...(computer !== bot.computer ? { computer } : {}),
        ...(browserOnComputer !== bot.browserOnComputer ? { browserOnComputer } : {}),
      };
      const result = await actions.editBot(bot.id, patch);
      if (!result.ok) return setError(result.error);
      toast.success(`Saved ${draft.name.trim()}`);
      onDone();
    });

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (!nameMissing) save();
      }}
      className="flex flex-col gap-5"
    >
      <FieldGroup>
        <Field data-invalid={nameMissing}>
          <FieldLabel htmlFor="edit-bot-name">Name</FieldLabel>
          <Input id="edit-bot-name" value={draft.name} onChange={(e) => update("name", e.target.value)} aria-invalid={nameMissing} />
          {nameMissing && <FieldError>Give your bot a name.</FieldError>}
        </Field>
        <Field>
          <FieldLabel htmlFor="edit-bot-role">Role</FieldLabel>
          <Input id="edit-bot-role" value={draft.role} onChange={(e) => update("role", e.target.value)} />
        </Field>
        <Field>
          <FieldLabel>Colour</FieldLabel>
          <ColorPicker value={draft.avatarColor} onChange={(c) => update("avatarColor", c)} />
        </Field>
        <Field>
          <FieldLabel htmlFor="edit-bot-description">What it does</FieldLabel>
          <Textarea id="edit-bot-description" rows={2} value={draft.description} onChange={(e) => update("description", e.target.value)} />
        </Field>
        <Field>
          <FieldLabel htmlFor="edit-bot-instructions">Instructions</FieldLabel>
          <Textarea id="edit-bot-instructions" rows={4} value={draft.instructions} onChange={(e) => update("instructions", e.target.value)} />
        </Field>
        <Field>
          <FieldLabel htmlFor="edit-bot-model">Model</FieldLabel>
          <ModelPicker id="edit-bot-model" value={draft.modelId} onChange={(v) => update("modelId", v)} />
        </Field>
        <Field>
          <FieldLabel htmlFor="edit-bot-backup-model">Backup model</FieldLabel>
          <ModelPicker id="edit-bot-backup-model" value={draft.backupModelId ?? ""} onChange={(v) => update("backupModelId", v)} emptyLabel="No backup" describedBy="edit-bot-backup-model-about" allowLocalAgents={false} />
          <FieldDescription id="edit-bot-backup-model-about">
            Answers instead when the model&apos;s provider is down, busy or over its limit, for the rest of that task. Pick one from another provider.
          </FieldDescription>
        </Field>
        <Field>
          <FieldLabel>Security level</FieldLabel>
          <SecurityLevelPicker
            value={draft.securityLevel}
            max={ceiling}
            locked={botLevelLocks(role, bot.securityLevel)}
            onChange={(l) => update("securityLevel", l)}
          />
        </Field>
        <Field>
          <FieldLabel>Computer</FieldLabel>
          <ComputerChoice value={draft.computer ?? "browser"} saved={bot.computer} onChange={(c) => update("computer", c)} />
        </Field>
        <BrowserOnComputer bot={bot} modelId={draft.modelId} value={draft.browserOnComputer} onChange={(on) => update("browserOnComputer", on)} />
        <Field>
          <FieldLabel htmlFor="edit-bot-budget">Monthly budget (USD)</FieldLabel>
          <Input id="edit-bot-budget" type="number" min={0} step={5} className="max-w-40" value={draft.monthlyBudgetUsd}
            readOnly={!canChangeBudget} aria-describedby={canChangeBudget ? undefined : "edit-bot-budget-hint"}
            onChange={(e) => update("monthlyBudgetUsd", Math.max(0, Number(e.target.value)))} />
          {!canChangeBudget && <FieldDescription id="edit-bot-budget-hint">Only owners and admins can change budgets.</FieldDescription>}
        </Field>
        <FieldSet>
          <FieldLegend variant="label">Limits per task</FieldLegend>
          <div className="flex gap-3">
            <LimitInput id="edit-bot-max-steps" label="Steps" max={200} value={draft.maxSteps ?? 0} readOnly={!canChangeBudget}
              onChange={(n) => update("maxSteps", n)} />
            <LimitInput id="edit-bot-max-minutes" label="Minutes" max={120} value={draft.maxMinutes ?? 0} readOnly={!canChangeBudget}
              onChange={(n) => update("maxMinutes", n)} />
          </div>
          <FieldDescription id="edit-bot-limits-hint">
            A task that reaches a limit you set here stops and offers Continue. Empty: the server&apos;s limits.
            {!canChangeBudget && " Only owners and admins can change them."}
          </FieldDescription>
        </FieldSet>
        <CarryOnChoice value={draft.carriesOn ?? true} onChange={(on) => update("carriesOn", on)} hasOwnLimits={!!draft.maxSteps || !!draft.maxMinutes} />
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="edit-bot-memory">Memory</FieldLabel>
            <FieldDescription>Remembers useful facts from chats and uses them later. Off keeps what it knows, but it stops learning and using it.</FieldDescription>
          </FieldContent>
          <Switch id="edit-bot-memory" checked={draft.memoryEnabled ?? true} onCheckedChange={(on) => update("memoryEnabled", on)} />
        </Field>
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="edit-bot-checks">Have another AI check its work</FieldLabel>
            <FieldDescription>Before you get an answer that took real work, a different model looks for mistakes. It can miss things, and it counts towards the budget.</FieldDescription>
          </FieldContent>
          <Switch id="edit-bot-checks" checked={draft.checksEnabled ?? true} onCheckedChange={(on) => update("checksEnabled", on)} />
        </Field>
      </FieldGroup>
      {error && <p role="alert" className="text-sm text-pretty text-destructive">{error}</p>}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={saving || nameMissing}>{saving ? "Saving…" : "Save changes"}</Button>
      </DialogFooter>
    </form>
  );
}
