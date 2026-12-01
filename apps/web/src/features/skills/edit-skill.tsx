import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { actions } from "@/data/store";
import type { SkillDetail } from "@/data/types";

/** Owners and admins: change when to use it and what it says (its other files stay). */
export function EditSkill({ skill, onDone }: { skill: SkillDetail; onDone: (saved: SkillDetail | null) => void }) {
  const [description, setDescription] = useState(skill.description);
  const [instructions, setInstructions] = useState(skill.instructions);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const unchanged = description.trim() === skill.description && instructions.trim() === skill.instructions.trim();

  async function save() {
    setBusy(true);
    setError("");
    const result = await actions.updateSkill(skill.id, { description: description.trim(), instructions: instructions.trim() });
    setBusy(false);
    if (result.ok) onDone(result.skill);
    else setError(result.error);
  }

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Field>
        <FieldLabel htmlFor="skill-edit-description">When to use it</FieldLabel>
        <Textarea id="skill-edit-description" value={description} onChange={(e) => setDescription(e.target.value)} rows={3} maxLength={1024} />
      </Field>
      <Field>
        <FieldLabel htmlFor="skill-edit-instructions">Instructions</FieldLabel>
        <Textarea
          id="skill-edit-instructions"
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          rows={14}
          maxLength={100_000}
          className="font-mono text-xs"
        />
        <FieldDescription>Markdown. Bots with this skill read the new text from their next message.</FieldDescription>
      </Field>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={() => onDone(null)} disabled={busy}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy || unchanged || !description.trim() || !instructions.trim()}>
          {busy ? "Saving…" : "Save"}
        </Button>
      </div>
    </form>
  );
}
