import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

const MOST_CHARS = 300; // the API's limit

interface LessonWordsProps {
  value: string;
  onChange: (value: string) => void;
  onCancel: () => void;
  disabled?: boolean;
  className?: string;
}

/** The sentence, in your words: on the card before you say yes, and on the bot's page after. */
export function LessonWords({ value, onChange, onCancel, disabled, className }: LessonWordsProps) {
  return (
    <Textarea
      autoFocus
      data-keeps-escape // it leaves the edit here, not the sheet around it
      aria-label="What the bot should do"
      value={value}
      maxLength={MOST_CHARS}
      rows={2}
      disabled={disabled}
      className={cn("text-base sm:text-[15px]", className)}
      onChange={(event) => onChange(event.target.value)}
      onKeyDown={(event) => event.key === "Escape" && onCancel()}
    />
  );
}
