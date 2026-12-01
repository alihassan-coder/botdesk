import { useId } from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldContent, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { AlwaysAllowOffer, RememberRule } from "@/data/types";

interface AlwaysAllowProps {
  offer: AlwaysAllowOffer;
  botName: string;
  /** The tool's title, like "Label an email". */
  title: string;
  /** What to save with Approve; null while unticked. */
  remember: RememberRule | null;
  onChange: (remember: RememberRule | null) => void;
  /** Why the API wouldn't save it (the card still waits). */
  error?: string;
  disabled?: boolean;
}

const lowerFirst = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);

/**
 * "Always allow" while approving (ADR 0026): a person's approval given in advance, for this bot.
 * It says exactly what it lets the bot do without asking: the whole action with any details, or
 * the commands that start with the words shown (a narrow suggestion you can change). Where taint
 * still makes the bot ask, it says that too, so nobody expects more than the rule gives.
 */
export function AlwaysAllow({ offer, botName, title, remember, onChange, error, disabled }: AlwaysAllowProps) {
  const id = useId();
  const isCommand = offer.commandPrefix !== undefined;
  const label = isCommand ? `Always allow ${botName} to run commands that start the same way` : `Always allow ${botName} to ${lowerFirst(title)}`;
  const stillAsks = offer.stillAsksWhenTainted
    ? ` Still asks once ${botName} has read outside content in that run (an email, a web page, a command's output).`
    : "";

  function toggle(on: boolean) {
    onChange(on ? (isCommand ? { commandPrefix: offer.commandPrefix } : {}) : null);
  }

  return (
    <div className="mt-3 flex flex-col gap-3 rounded-xl border border-dashed border-brand/30 p-3">
      <Field orientation="horizontal">
        <Checkbox id={`${id}-on`} checked={remember !== null} disabled={disabled} onCheckedChange={(v) => toggle(v === true)} />
        <FieldContent>
          <FieldLabel htmlFor={`${id}-on`} className="font-normal">{label}</FieldLabel>
          {!isCommand && <FieldDescription className="text-xs">With any details, from now on, without asking.{stillAsks}</FieldDescription>}
        </FieldContent>
      </Field>
      {isCommand && remember !== null && (
        <Field data-invalid={error ? true : undefined} className="gap-1.5 pl-7">
          <FieldLabel htmlFor={`${id}-words`} className="text-xs font-normal text-muted-foreground">Commands starting with</FieldLabel>
          <Input
            id={`${id}-words`}
            value={remember.commandPrefix ?? ""}
            onChange={(e) => onChange({ commandPrefix: e.target.value })}
            disabled={disabled}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-error` : `${id}-help`}
            className="h-8 font-mono text-xs"
            spellCheck={false}
            autoCapitalize="off"
            autoCorrect="off"
          />
          {error ? (
            <FieldError id={`${id}-error`}>{error}</FieldError>
          ) : (
            <FieldDescription id={`${id}-help`} className="text-xs">
              Whole words only: <code className="font-mono">npm test</code> covers <code className="font-mono">npm test --watch</code>, never{" "}
              <code className="font-mono">npm testx</code> or commands joined with ; &amp;&amp; |.{stillAsks}
            </FieldDescription>
          )}
        </Field>
      )}
    </div>
  );
}
