import { Field, FieldContent, FieldDescription, FieldLabel, FieldTitle } from "@/components/ui/field";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";

export type AiWay = "plan" | "key";

const WAYS: { id: AiWay; title: string; description: string }[] = [
  {
    id: "plan",
    title: "Use a plan you already have",
    description: "Claude Code, Codex or OpenCode on your computer. Your bots answer you while it's on.",
  },
  {
    id: "key",
    title: "Paste an API key",
    description: "Anthropic, OpenAI, Gemini, OpenRouter or Groq. Your bots answer the whole team, any time.",
  },
];

/** The two ways to give bots an AI, side by side and equal: what each is, and what it means for the team. */
export function AiWays({ value, onChange }: { value: AiWay | null; onChange: (way: AiWay) => void }) {
  return (
    <RadioGroup value={value ?? ""} onValueChange={(way) => onChange(way as AiWay)} aria-label="Where the AI comes from" className="gap-3 sm:grid-cols-2">
      {WAYS.map((way) => (
        <FieldLabel key={way.id} htmlFor={`ai-way-${way.id}`} className="h-full rounded-2xl! *:data-[slot=field]:p-4!">
          <Field orientation="horizontal">
            <FieldContent>
              <FieldTitle>{way.title}</FieldTitle>
              <FieldDescription className="text-pretty">{way.description}</FieldDescription>
            </FieldContent>
            <RadioGroupItem id={`ai-way-${way.id}`} value={way.id} />
          </Field>
        </FieldLabel>
      ))}
    </RadioGroup>
  );
}
