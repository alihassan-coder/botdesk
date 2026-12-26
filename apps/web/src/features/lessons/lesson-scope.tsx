import { useId } from "react";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const MINE = "mine";
const EVERYONE = "everyone";

interface LessonScopeProps {
  botName: string;
  forEveryone: boolean;
  /** Only who may change the bot's instructions may change how it works for others. */
  canTeachEveryone: boolean;
  onChange: (forEveryone: boolean) => void;
  disabled: boolean;
}

/** Whose chats the lesson counts in. Yours, unless you may teach the bot for everyone and choose to. */
export function LessonScope({ botName, forEveryone, canTeachEveryone, onChange, disabled }: LessonScopeProps) {
  const id = useId();
  if (!canTeachEveryone) {
    return (
      <p className="mt-3 text-[13px] text-pretty">
        Only in your own chats with {botName}, not in groups. Only somebody who may change its instructions can teach it for everyone.
      </p>
    );
  }
  return (
    <Field className="mt-3 gap-1.5">
      <FieldLabel htmlFor={id} className="text-[13px] font-normal">Where it counts</FieldLabel>
      <Select value={forEveryone ? EVERYONE : MINE} onValueChange={(value) => onChange(value === EVERYONE)} disabled={disabled}>
        <SelectTrigger id={id} aria-describedby={`${id}-about`} className="w-full max-sm:data-[size=default]:h-11 sm:w-fit">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={MINE}>My own chats with {botName}</SelectItem>
          <SelectItem value={EVERYONE}>Everyone&apos;s chats with {botName}</SelectItem>
        </SelectContent>
      </Select>
      <FieldDescription id={`${id}-about`} className="text-xs">
        {forEveryone ? "It works this way for your whole team, in groups too." : "Nothing changes for your teammates, or in groups."}
      </FieldDescription>
    </Field>
  );
}
