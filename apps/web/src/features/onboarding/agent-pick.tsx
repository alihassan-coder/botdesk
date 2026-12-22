import { useId } from "react";
import { toast } from "sonner";
import { LocalAgentLogo } from "@/components/local-agent-logo";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { actions, useDefaultModel } from "@/data/store";
import type { LocalAgent } from "@/data/types";
import { LOCAL_PROVIDER, parseLocalModel } from "@/lib/local-agents";

/**
 * Which of this computer's ready tools bots use, saved as the organization's default model. With one
 * tool there's nothing to pick: BotDesk uses it already, unless it would bill an API key.
 */
export function AgentPick({ agents }: { agents: LocalAgent[] }) {
  const id = useId();
  const used = parseLocalModel(useDefaultModel()?.id ?? "")?.agent ?? "";
  if (agents.length === 0 || (agents.length === 1 && used)) return null;

  const pick = async (agent: string) => {
    const result = await actions.setDefaultModel(`${LOCAL_PROVIDER}:${agent}/default`);
    if (!result.ok) toast.error(result.error);
  };

  return (
    <Field>
      <FieldLabel htmlFor={id}>Your bots use</FieldLabel>
      <Select value={used} onValueChange={(agent) => void pick(agent)}>
        <SelectTrigger id={id} aria-describedby={`${id}-help`} className="w-full"><SelectValue placeholder="Pick a tool" /></SelectTrigger>
        <SelectContent>
          {agents.map((agent) => (
            <SelectItem key={agent.id} value={agent.id}><LocalAgentLogo agent={agent.id} /> {agent.name}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      <FieldDescription id={`${id}-help`}>For every bot without a model of its own. Teammates need the same tool, or a key in Models &amp; keys.</FieldDescription>
    </Field>
  );
}
