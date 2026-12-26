import { useState, type ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions } from "@/data/store";
import { SecretField } from "./secret-field";

interface SlackSetupProps {
  /** Left out when only the keys change: the app is there already. */
  makeAppUrl?: string;
  onDone: () => void;
  onCancel?: () => void;
}

/** The way through Slack's own pages, one step after the other, with each key's field next to where it comes from. */
export function SlackSetup({ makeAppUrl, onDone, onCancel }: SlackSetupProps) {
  const [appKey, setAppKey] = useState("");
  const [botKey, setBotKey] = useState("");
  const [tried, setTried] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const missing = { app: !appKey.trim(), bot: !botKey.trim() };

  async function save() {
    setTried(true);
    setError("");
    if (missing.app || missing.bot) return;
    setChecking(true);
    const result = await actions.saveSlackKeys({ appKey, botKey });
    setChecking(false);
    if (!result.ok) return setError(result.error);
    toast.success("Slack is set up. Everyone can connect their own now.");
    onDone();
  }

  return (
    <form noValidate aria-label="Set up Slack" className="flex max-w-xl flex-col gap-6" onSubmit={(e) => { e.preventDefault(); if (!checking) void save(); }}>
      <ol className="flex flex-col gap-6">
        {makeAppUrl && (
          <Step number={1} title="Make the app">
            <p>Slack opens with everything filled in. Choose your workspace, then press Next and Create.</p>
            <Button asChild variant="outline" className="self-start max-sm:h-11">
              <a href={makeAppUrl} target="_blank" rel="noreferrer">Make the app <ExternalLink aria-hidden /></a>
            </Button>
          </Step>
        )}
        <Step number={makeAppUrl ? 2 : 1} title="Paste the app key">
          <p>
            In Slack, on Basic Information, scroll to App-Level Tokens and press Generate Token and Scopes. Name it BotDesk, add the
            scope <code>connections:write</code>, press Generate, then Copy.
          </p>
          <SecretField id="slack-app-key" label="App key, starts with xapp" value={appKey} onChange={(value) => { setAppKey(value); setError(""); }}
            problem={tried && missing.app ? "Paste the app key." : undefined} keepsSaved={false} />
        </Step>
        <Step number={makeAppUrl ? 3 : 2} title="Install it and paste the bot key">
          <p>On the left press Install App, then Install, then Allow. Copy the Bot User OAuth Token.</p>
          <SecretField id="slack-bot-key" label="Bot key, starts with xoxb" value={botKey} onChange={(value) => { setBotKey(value); setError(""); }}
            problem={tried && missing.bot ? "Paste the bot key." : undefined} keepsSaved={false} />
        </Step>
      </ol>
      <p className="text-sm text-pretty text-muted-foreground">
        Slack doesn&apos;t allow its messages to be used for training AI. Some free AI plans do that, such as Google&apos;s free Gemini.
        Use a plan that doesn&apos;t.
      </p>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex gap-2">
        <Button type="submit" className="max-sm:h-11" disabled={checking}>{checking && <Spinner />} {checking ? "Checking…" : "Check and save"}</Button>
        {onCancel && <Button type="button" variant="ghost" className="max-sm:h-11" onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}

function Step({ number, title, children }: { number: number; title: string; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[1.75rem_minmax(0,1fr)] gap-x-3 text-sm">
      <span aria-hidden className="grid size-7 place-items-center rounded-full bg-muted font-medium tabular-nums">{number}</span>
      <div className="flex flex-col gap-3 pt-1">
        <h3 className="font-medium">{title}</h3>
        <div className="flex flex-col gap-3 text-pretty text-muted-foreground [&_code]:text-foreground [&_label]:text-foreground">{children}</div>
      </div>
    </li>
  );
}
