import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Activity, ExternalLink, Plus } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { RadioGroup } from "@/components/ui/radio-group";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { TimeAgo } from "@/components/time-ago";
import { actions, useAuthStatus, useCurrentUser, useOrg, useTracing } from "@/data/store";
import type { Tracing, TracingInput } from "@/data/types";
import { maskedKey } from "@/lib/models";
import { ProviderOption } from "./provider-option";
import { SecretField } from "./secret-field";
import { TextField } from "./text-field";

const REGIONS = [
  { id: "us", name: "United States", hint: "api.smith.langchain.com" },
  { id: "eu", name: "Europe", hint: "eu.api.smith.langchain.com" },
] as const;

const regionName = (region: Tracing["region"]) => (region === "eu" ? "Europe" : "United States");

/** The settings as they'd be sent again, with the saved key kept (an empty `apiKey`). */
const inputOf = (t: Tracing): TracingInput => ({
  apiKey: "", region: t.region, project: t.project, workspaceId: t.workspaceId ?? null, enabled: t.enabled, hideContents: t.hideContents,
});

/**
 * Settings → Models & keys: LangSmith tracing of the bots' runs (ADR 0023). Shows where traces go
 * and whether they're on; owners and admins set it up, pause it with the switch, change or remove it.
 * Members see the same, read-only.
 */
export function TracingCard() {
  const load = useTracing();
  const canManage = useCurrentUser().role !== "member";
  const authStatus = useAuthStatus();
  const orgId = useOrg().id;
  const [changing, setChanging] = useState(false);
  const [toggling, setToggling] = useState(false);
  const changeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (authStatus === "signed-in") void actions.loadTracing();
  }, [authStatus, orgId]);

  const close = () => {
    flushSync(() => setChanging(false));
    changeButton.current?.focus();
  };

  if (!load.current) {
    return load.status === "error" ? (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-sm">
        Couldn&apos;t load tracing.
        <Button size="sm" variant="outline" onClick={() => void actions.loadTracing()}>Try again</Button>
      </div>
    ) : (
      <Skeleton className="h-20 rounded-2xl" aria-label="Loading tracing" />
    );
  }

  const tracing = load.current;
  const configured = Boolean(tracing.provider);

  async function toggle(enabled: boolean) {
    setToggling(true);
    const result = await actions.saveTracing({ ...inputOf(tracing), enabled });
    setToggling(false);
    if (!result.ok) return void toast.error(result.error);
    toast.success(enabled ? "Tracing to LangSmith" : "Tracing paused");
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start gap-3 rounded-2xl border p-4">
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-muted text-muted-foreground" aria-hidden>
          <Activity className="size-4" />
        </span>
        <div className="min-w-0 flex-1 basis-48">
          {configured ? (
            <>
              <p className="font-medium">{tracing.enabled ? "Tracing to LangSmith" : "LangSmith tracing is paused"}</p>
              <p className="text-xs text-muted-foreground">
                Project {tracing.project} in {regionName(tracing.region)}, key {maskedKey(tracing.keyHint)}
                {tracing.checkedAt && <>, checked <TimeAgo iso={tracing.checkedAt} /></>}
              </p>
              {tracing.hideContents && <p className="text-xs text-muted-foreground">Message contents are hidden: names, timings and token counts only.</p>}
            </>
          ) : (
            <>
              <p className="font-medium">LangSmith tracing is off</p>
              <p className="text-sm text-pretty text-muted-foreground">
                See every step of a bot&apos;s run (what the model was sent, what it answered, each tool call and how long it took) in your own LangSmith project.
              </p>
            </>
          )}
        </div>
        {canManage && configured && !changing && (
          <div className="flex items-center gap-2">
            <Switch checked={tracing.enabled} disabled={toggling} onCheckedChange={(on) => void toggle(on)} aria-label="Send traces to LangSmith" />
          </div>
        )}
        {canManage && !changing && (
          <div className="flex gap-2">
            <Button ref={changeButton} size="sm" variant={configured ? "outline" : "default"} onClick={() => setChanging(true)}>
              {configured ? "Change" : <><Plus /> Set up</>}
            </Button>
            {configured && <RemoveButton onRemoved={() => changeButton.current?.focus()} />}
          </div>
        )}
        {configured && tracing.projectUrl && (
          <Button size="sm" variant="ghost" asChild>
            <a href={tracing.projectUrl} target="_blank" rel="noreferrer">
              Open LangSmith <ExternalLink />
            </a>
          </Button>
        )}
      </div>
      {changing && <TracingForm current={tracing} onDone={close} />}
      {!canManage && <p className="text-sm text-muted-foreground">Only owners and admins can change tracing.</p>}
    </div>
  );
}

/** Set up or change tracing (owners and admins). The API checks a new key with LangSmith first. */
function TracingForm({ current, onDone }: { current: Tracing; onDone: () => void }) {
  const configured = Boolean(current.provider);
  const [apiKey, setApiKey] = useState("");
  const [region, setRegion] = useState<Tracing["region"]>(current.region);
  const [project, setProject] = useState(current.project);
  const [workspaceId, setWorkspaceId] = useState(current.workspaceId ?? "");
  const [hideContents, setHideContents] = useState(current.hideContents);
  const [tried, setTried] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const keyNeeded = !configured || region !== current.region;
  const keyProblem = keyNeeded && !apiKey.trim() ? (configured ? "The region changed: paste the key again." : "Paste your LangSmith API key.") : undefined;
  const projectProblem = project.trim() ? undefined : "Name the project traces go to.";

  async function save() {
    setTried(true);
    if (keyProblem || projectProblem) return;
    setChecking(true);
    setError("");
    const result = await actions.saveTracing({
      apiKey, region, project: project.trim(), workspaceId: workspaceId.trim() || null, enabled: configured ? current.enabled : true, hideContents,
    });
    setChecking(false);
    if (!result.ok) return setError(result.error);
    toast.success(configured ? "Tracing saved" : "Tracing to LangSmith");
    onDone();
  }

  return (
    <form noValidate aria-label={configured ? "Change LangSmith tracing" : "Set up LangSmith tracing"} className="flex flex-col gap-6 rounded-2xl border p-4"
      onSubmit={(e) => { e.preventDefault(); if (!checking) void save(); }}>
      <FieldGroup>
        <SecretField id="tracing-key" label="API key" value={apiKey} keepsSaved={configured && region === current.region}
          problem={error || (tried ? keyProblem : undefined)} onChange={(value) => { setApiKey(value); setError(""); }} />
      </FieldGroup>

      <FieldSet>
        <FieldLegend variant="label">Region</FieldLegend>
        <RadioGroup value={region} onValueChange={(value) => { setRegion(value as Tracing["region"]); setError(""); }}>
          {REGIONS.map((r) => <ProviderOption key={r.id} group="tracing-region" value={r.id} label={r.name} hint={r.hint} />)}
        </RadioGroup>
      </FieldSet>

      <FieldGroup>
        <TextField id="tracing-project" label="Project" value={project} onChange={setProject} problem={tried ? projectProblem : undefined}
          hint="Traces go to this project in LangSmith; it's made on the first trace." />
        <TextField id="tracing-workspace" label="Workspace ID (optional)" value={workspaceId} onChange={(value) => { setWorkspaceId(value); setError(""); }}
          hint="Only for a key that reaches several workspaces. Copy it from LangSmith's settings." />
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="tracing-hide">Hide message contents</FieldLabel>
            <FieldDescription>
              Traces then carry names, timings, token counts and errors only. Otherwise they include what bots read and write:
              messages, emails, files&apos; text and tool results.
            </FieldDescription>
          </FieldContent>
          <Switch id="tracing-hide" checked={hideContents} onCheckedChange={setHideContents} />
        </Field>
      </FieldGroup>

      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={checking}>{checking ? "Checking…" : "Check and save"}</Button>
      </div>
    </form>
  );
}

function RemoveButton({ onRemoved }: { onRemoved: () => void }) {
  const remove = async () => {
    const result = await actions.removeTracing();
    if (!result.ok) return void toast.error(result.error);
    toast.success("Tracing removed");
    onRemoved();
  };
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive">Remove</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove LangSmith tracing?</AlertDialogTitle>
          <AlertDialogDescription>
            BotDesk forgets the key and stops sending traces. What LangSmith already has stays in your project there.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={remove}>Remove</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
