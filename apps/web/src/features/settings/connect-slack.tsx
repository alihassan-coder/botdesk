import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions } from "@/data/store";
import type { SlackCode } from "@/data/types";
import { CopyCommand } from "@/features/local-agents/copy-command";
import { useNow } from "@/hooks/use-now";
import { minutesLeft } from "@/lib/always-on";

const LOOK_EVERY = 3_000;

/** Not connected yet: what it means, then a line to send in Slack. Connected there, this page notices by itself. */
export function ConnectSlack({ workspace, openUrl }: { workspace: string; openUrl: string | null }) {
  const [code, setCode] = useState<Extract<SlackCode, { ok: true }> | null>(null);
  const [making, setMaking] = useState(false);

  useEffect(() => {
    if (!code) return;
    const timer = setInterval(() => void actions.loadMySlack(), LOOK_EVERY);
    return () => clearInterval(timer);
  }, [code]);

  async function newCode() {
    setMaking(true);
    const made = await actions.newSlackCode();
    setMaking(false);
    if (made.ok) setCode(made);
    else toast.error(made.error);
  }

  if (code) return <SendThis code={code} openUrl={openUrl} making={making} onNewCode={() => void newCode()} />;
  return (
    <div className="flex flex-col items-start gap-4 text-sm">
      <div className="flex flex-col gap-2 text-pretty text-muted-foreground">
        <p>
          Messages, files and approvals in this conversation are also kept by Slack, under your company&apos;s rules. People who manage{" "}
          {workspace} may be able to read them. Your phone may show the start of a message on its lock screen.
        </p>
        <p>Chats you don&apos;t start in Slack stay in BotDesk.</p>
      </div>
      <Button className="max-sm:h-11" disabled={making} onClick={() => void newCode()}>{making && <Spinner />} Connect my Slack</Button>
    </div>
  );
}

function SendThis({ code, openUrl, making, onNewCode }: { code: Extract<SlackCode, { ok: true }>; openUrl: string | null; making: boolean; onNewCode: () => void }) {
  const now = useNow();
  const left = now === null ? null : minutesLeft(code.expiresAt, now);

  if (now !== null && left === null) {
    return (
      <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-sm">
        <span className="min-w-0 flex-1 basis-48 text-pretty">This code has run out. A new one works for 10 minutes.</span>
        <Button size="sm" className="max-sm:h-11" disabled={making} onClick={onNewCode}>Make a new code</Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-3 rounded-2xl border p-4 text-sm">
      <p className="text-pretty">Send this to BotDesk in Slack, then press Yes there. It works for {left ?? 10} {left === 1 ? "minute" : "minutes"}, once.</p>
      <code className="rounded-lg bg-muted px-3 py-2.5 text-base break-all select-all">{code.message}</code>
      <div className="flex flex-wrap items-center gap-2">
        <CopyCommand command={code.message} label="Copy" />
        {openUrl && (
          <Button asChild size="sm" variant="outline">
            <a href={openUrl} target="_blank" rel="noreferrer">Open Slack <ExternalLink aria-hidden /></a>
          </Button>
        )}
        <span role="status" className="flex items-center gap-2 text-muted-foreground"><Spinner aria-hidden /> Waiting for your message</span>
      </div>
    </div>
  );
}
