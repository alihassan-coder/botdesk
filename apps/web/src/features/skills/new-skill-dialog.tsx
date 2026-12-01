import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { actions } from "@/data/store";
import { skillNameProblem, toSkillName } from "@/lib/skills";

/** Owners and admins: write a new skill (its name, when to use it, what to do). Opens it once saved. */
export function NewSkillDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (skillId: string) => void }) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-xl">
        {open && (
          <NewSkillForm
            onClose={onClose}
            onCreated={(skillId) => {
              onClose();
              onCreated(skillId);
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function NewSkillForm({ onClose, onCreated }: { onClose: () => void; onCreated: (skillId: string) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const nameProblem = name ? skillNameProblem(name) : null;
  const ready = name && !nameProblem && description.trim() && instructions.trim();

  async function submit() {
    setBusy(true);
    setError("");
    const result = await actions.createSkill({ name, description: description.trim(), instructions: instructions.trim() });
    setBusy(false);
    if (result.ok) onCreated(result.skillId);
    else setError(result.error);
  }

  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready) void submit();
      }}
    >
      <DialogHeader>
        <DialogTitle>New skill</DialogTitle>
        <DialogDescription>Write down how your team does one kind of task. Then switch it on for the bots that do it.</DialogDescription>
      </DialogHeader>
      <Field data-invalid={Boolean(nameProblem)}>
        <FieldLabel htmlFor="skill-name">Name</FieldLabel>
        <Input
          id="skill-name"
          value={name}
          onChange={(e) => setName(toSkillName(e.target.value))}
          placeholder="customer-replies"
          className="font-mono"
          maxLength={64}
          autoComplete="off"
          aria-invalid={Boolean(nameProblem)}
          autoFocus
        />
        {nameProblem ? <FieldError>{nameProblem}</FieldError> : <FieldDescription>Lowercase words joined by hyphens.</FieldDescription>}
      </Field>
      <Field>
        <FieldLabel htmlFor="skill-description">When to use it</FieldLabel>
        <Textarea
          id="skill-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={2}
          maxLength={1024}
          placeholder="How we answer customer email. Use for any reply to a customer."
        />
        <FieldDescription>Bots read this to decide when they need the skill, so say what it&apos;s for.</FieldDescription>
      </Field>
      <Field>
        <FieldLabel htmlFor="skill-instructions">Instructions</FieldLabel>
        <Textarea
          id="skill-instructions"
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          rows={10}
          maxLength={100_000}
          className="font-mono text-xs"
          placeholder={"1. Thank them by name in the first line.\n2. Answer the question first.\n3. Keep it under 120 words."}
        />
        <FieldDescription>Markdown. The steps, rules and examples a bot follows for this task.</FieldDescription>
      </Field>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button type="submit" disabled={!ready || busy}>
          {busy ? "Saving…" : "Save skill"}
        </Button>
      </DialogFooter>
    </form>
  );
}
