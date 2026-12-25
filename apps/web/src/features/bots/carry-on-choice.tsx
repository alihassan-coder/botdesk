import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const GOES_ON = "goes-on";
const WAITS = "waits";

interface CarryOnChoiceProps {
  /** Whether the bot goes on by itself. */
  value: boolean;
  onChange: (goesOn: boolean) => void;
  /** Somebody gave the bot a limit per task: it always stops there. */
  hasOwnLimits: boolean;
}

/** What a bot does when a task is longer than one run may be (ADR 0054). */
export function CarryOnChoice({ value, onChange, hasOwnLimits }: CarryOnChoiceProps) {
  return (
    <Field>
      <FieldLabel htmlFor="edit-bot-carry-on">When a long task reaches its limit</FieldLabel>
      <Select value={value && !hasOwnLimits ? GOES_ON : WAITS} disabled={hasOwnLimits} onValueChange={(v) => onChange(v === GOES_ON)}>
        <SelectTrigger id="edit-bot-carry-on" aria-describedby="edit-bot-carry-on-about" className="w-full sm:w-fit">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={GOES_ON}>Keep going by itself</SelectItem>
          <SelectItem value={WAITS}>Stop and offer Continue</SelectItem>
        </SelectContent>
      </Select>
      <FieldDescription id="edit-bot-carry-on-about">
        {hasOwnLimits
          ? "It has a limit of its own above, so it stops there."
          : "It keeps going only while its plan isn't done and it's getting somewhere: up to 3 more rounds, within its budget. You can stop it at any time."}
      </FieldDescription>
    </Field>
  );
}
