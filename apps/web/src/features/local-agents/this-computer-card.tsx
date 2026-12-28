import { useTransition } from "react";
import { FolderOpen, Laptop } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { actions, useDesktops } from "@/data/store";
import type { LocalAgentsState } from "@/data/types";
import { localAgentName } from "@/lib/local-agents";
import { cn } from "@/lib/utils";
import { AskingSites } from "./asking-sites";
import { ForgetSitesButton } from "./forget-sites-button";
import { RenameDesktopDialog } from "./rename-desktop-dialog";
import { UnlinkDesktopButton } from "./unlink-desktop-button";

/**
 * "This computer" in the desktop app: whether it works for your bots, its name, and the folder its
 * tools work in. A computer linked to someone else's account (the app's desktop isn't one of yours)
 * offers to work for you instead: linking again replaces that link. A link deleted on your account
 * that this computer couldn't forget (`brokenLink`) says so, with "Unlink here" to try again.
 */
export function ThisComputerCard({ state, brokenLink = false }: { state: LocalAgentsState; brokenLink?: boolean }) {
  const desktops = useDesktops();
  const mine = state.linked && !brokenLink ? desktops.items.find((d) => d.id === state.desktopId) : undefined;
  const someoneElses = state.linked && !brokenLink && !mine && desktops.status === "ready";
  const [linking, startLinking] = useTransition();
  const [forgetting, startForgetting] = useTransition();

  const forget = () =>
    startForgetting(async () => {
      const result = await actions.forgetThisComputer();
      if (!result.ok) toast.error(result.error);
    });

  const link = () =>
    startLinking(async () => {
      const result = await actions.linkThisComputer();
      if (result.ok) toast.success("This computer works for your bots now");
      else toast.error(result.error);
    });

  return (
    <div className="flex flex-col divide-y rounded-2xl border">
      <div className="flex flex-wrap items-center gap-3 p-4">
        <span className={cn("grid size-9 shrink-0 place-items-center rounded-[10px]", mine ? "bg-brand/10 text-brand" : "bg-muted text-muted-foreground")}>
          <Laptop className="size-4.5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1 basis-40">
          <p className="flex items-center gap-1 font-medium">
            <span className="truncate">{mine?.name ?? state.computerName}</span>
            {mine && <RenameDesktopDialog desktop={mine} />}
          </p>
          <p className="text-sm text-muted-foreground" role="status">
            {brokenLink ? <>This computer&apos;s link no longer works.</> : <LinkState state={state} mine={mine !== undefined} someoneElses={someoneElses} />}
          </p>
        </div>
        {brokenLink ? (
          <Button size="sm" variant="outline" disabled={forgetting} onClick={forget}>{forgetting ? "Unlinking…" : "Unlink here"}</Button>
        ) : mine ? (
          <UnlinkDesktopButton desktopId={mine.id} name={mine.name} thisComputer />
        ) : (
          (!state.linked || someoneElses || state.connection === "unlinked") && (
            <Button size="sm" disabled={linking} onClick={link}>
              {linking ? "Linking…" : someoneElses ? "Use this computer for me" : "Use this computer"}
            </Button>
          )
        )}
      </div>

      {state.activeTurns.length > 0 && (
        <ul className="flex flex-col gap-1 px-4 py-3 text-sm" aria-label="Working now">
          {state.activeTurns.map((turn) => (
            <li key={turn.id} className="flex items-center gap-2">
              <span className="size-2 animate-pulse rounded-full bg-working motion-reduce:animate-none" aria-hidden />
              {turn.botName} is working in {localAgentName(turn.agent)}
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 p-4">
        <div className="min-w-0 flex-1 basis-48">
          <p className="text-sm font-medium">Working folder</p>
          <p translate="no" className="truncate font-mono text-xs text-muted-foreground" title={state.folder}>{state.folder}</p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => void actions.chooseLocalAgentsFolder().then(showError)}>Change</Button>
          <Button size="sm" variant="ghost" onClick={() => void actions.openLocalAgentsFolder().then(showError)}>
            <FolderOpen /> Open
          </Button>
        </div>
      </div>

      {state.browserKept && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 p-4">
          <div className="min-w-0 flex-1 basis-48">
            <p className="text-sm font-medium">Your bots&apos; browser</p>
            <p className="text-sm text-pretty text-muted-foreground">Sites you signed in to there stay signed in, for your bots only.</p>
          </div>
          <ForgetSitesButton />
          {state.asksOn.length > 0 && <AskingSites sites={state.asksOn} />}
        </div>
      )}

      {!state.secureStorage && (
        <p className="px-4 py-3 text-sm text-pretty text-muted-foreground">
          This computer has no safe place to keep the link, so it lasts until you close the app.
        </p>
      )}
    </div>
  );
}

const showError = (result: { ok: boolean; error?: string }) => {
  if (!result.ok && result.error) toast.error(result.error);
};

function LinkState({ state, mine, someoneElses }: { state: LocalAgentsState; mine: boolean; someoneElses: boolean }) {
  if (state.connection === "unlinked") return <>Unlinked from your account. Use it again to let your bots work here.</>;
  if (someoneElses) return <>Linked to someone else&apos;s account.</>;
  if (!state.linked) return <>Your bots can&apos;t work here yet.</>;
  if (!mine) return <>Linked</>;
  const dot = { online: "bg-success", connecting: "bg-working animate-pulse motion-reduce:animate-none", offline: "bg-muted-foreground/40", off: "bg-muted-foreground/40" }[
    state.connection
  ];
  const words = { online: "Connected: your bots can work here", connecting: "Connecting…", offline: "Offline, trying again", off: "Not connected" }[state.connection];
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cn("size-2 shrink-0 rounded-full", dot)} aria-hidden />
      {words}
    </span>
  );
}
