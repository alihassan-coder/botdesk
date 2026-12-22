import { useState } from "react";
import Link from "next/link";
import { CircleCheck, CircleDashed } from "lucide-react";
import { useConnectors, useServerConnectors } from "@/data/store";
import type { Template } from "@/data/types";
import { AccountConnectDialog } from "@/features/apps/account-connect-dialog";
import { GOOGLE_SETUP_GUIDE_URL } from "@/lib/connections";
import type { TemplateNeeds } from "@/lib/template-needs";

const LINK = "font-medium text-foreground underline underline-offset-4";

/** "Ready to go", or the one thing this bot needs first and where to get it. */
export function TemplateReadiness({ template, needs }: { template: Template; needs: TemplateNeeds }) {
  if (needs.kind === "ready") {
    return (
      <p className="flex items-center gap-1.5 text-sm">
        <CircleCheck className="size-4 shrink-0 text-success" aria-hidden />
        {needs.with ? `Ready to go, with ${needs.with} on your computer` : "Ready to go"}
      </p>
    );
  }
  return (
    <p className="flex items-start gap-1.5 text-sm text-pretty text-muted-foreground">
      <CircleDashed className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>
        {needs.kind === "model" && <>Needs: an AI model. <Link href="/settings/models" className={LINK}>Add a key</Link></>}
        {needs.kind === "local-agent" && (
          <>Needs: the BotDesk desktop app, with a coding tool like Claude Code or Codex. <Link href="/settings/local-agents" className={LINK} aria-label={`Set up a coding tool for ${template.name}`}>Set it up</Link></>
        )}
        {needs.kind === "app" && <NeedsApp appId={needs.app} canConnect={needs.canConnect} />}
      </span>
    </p>
  );
}

function NeedsApp({ appId, canConnect }: { appId: string; canConnect: boolean }) {
  const [connecting, setConnecting] = useState(false);
  const connector = useServerConnectors().items.find((c) => c.id === appId);
  const demoName = useConnectors().find((c) => c.id === appId)?.name;
  const name = connector?.name ?? demoName ?? appId;

  if (!canConnect) {
    return <>Needs: {name}, which isn&apos;t set up on this server yet. <a className={LINK} href={GOOGLE_SETUP_GUIDE_URL} target="_blank" rel="noreferrer">How to set it up</a></>;
  }
  if (!connector) return <>Needs: {name}. <Link href="/apps" className={LINK}>Connect {name}</Link></>;
  return (
    <>
      Needs: {name}. <button type="button" className={LINK} onClick={() => setConnecting(true)}>Connect {name}</button>
      <AccountConnectDialog connector={connecting ? connector : null} onClose={() => setConnecting(false)} />
    </>
  );
}
