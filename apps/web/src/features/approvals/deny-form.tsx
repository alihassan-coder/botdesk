import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { FINGER } from "./finger";

const MAX_NOTE = 500; // the API's limit

interface DenyFormProps {
  botName: string;
  denying: boolean;
  onDeny: (note: string) => void;
  onBack: () => void;
}

/**
 * Deny, with room to say what was wrong. Optional: Enter denies as it is. The bot reads the reason before
 * it carries on, and the next card like this one remembers it.
 */
export function DenyForm({ botName, denying, onDeny, onBack }: DenyFormProps) {
  const id = useId();
  const [note, setNote] = useState("");

  return (
    <form
      className="mt-3 flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        onDeny(note.trim());
      }}
    >
      <Field className="gap-1.5">
        <FieldLabel htmlFor={`${id}-note`} className="text-[13px] font-normal">
          What was wrong? <span className="text-muted-foreground">(optional)</span>
        </FieldLabel>
        <Input
          id={`${id}-note`}
          autoFocus
          value={note}
          maxLength={MAX_NOTE}
          onChange={(event) => setNote(event.target.value)}
          onKeyDown={(event) => event.key === "Escape" && onBack()}
          disabled={denying}
          aria-describedby={`${id}-help`}
          autoComplete="off"
        />
        <FieldDescription id={`${id}-help`} className="text-xs">{botName} reads this before it carries on.</FieldDescription>
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" className={FINGER} disabled={denying}>{denying && <Spinner />} Deny</Button>
        <Button type="button" size="sm" variant="ghost" className={FINGER} onClick={onBack} disabled={denying}>Back</Button>
      </div>
    </form>
  );
}
