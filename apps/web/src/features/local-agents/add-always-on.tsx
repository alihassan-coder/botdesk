import { Fragment } from "react";
import Link from "next/link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { CodeBlock, CodeBlockContent } from "@/components/ui/code-block";
import { DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import type { NewLinkCode } from "@/data/store";
import { useNow } from "@/hooks/use-now";
import { minutesLeft } from "@/lib/always-on";
import { CopyCommand } from "./copy-command";

/** What you need, the one command to run on the other computer, and that this page waits for it. */
export function AddAlwaysOn({ link, onNewCode }: { link: NewLinkCode | null; onNewCode: () => void }) {
  return (
    <>
      <DialogHeader className="pr-8">
        <DialogTitle>Add a computer that&apos;s always on</DialogTitle>
        <DialogDescription>Your bots work there on the AI plan you already have, and ask you here before anything risky, as always.</DialogDescription>
      </DialogHeader>
      <div className="flex flex-col gap-1.5">
        <h3 className="font-medium">What you need</h3>
        <ul className="flex list-disc flex-col gap-1 pl-5 text-pretty text-muted-foreground marker:text-muted-foreground/60">
          <li>
            A computer of your own with Linux or macOS that never goes to sleep. On Windows, use the{" "}
            <Link href="/downloads" className="text-foreground underline underline-offset-4">desktop app</Link>.
          </li>
          <li>Node.js 22 or newer on it.</li>
          <li>Claude Code, Codex or OpenCode on it, signed in as you.</li>
        </ul>
      </div>
      <div className="flex flex-col gap-2">
        <h3 className="font-medium">Run this there, in a terminal</h3>
        {link === null && <Skeleton className="h-24 rounded-lg" aria-label="Making a link code" />}
        {link?.ok === false && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3">
            <span className="min-w-0 flex-1 basis-48 text-pretty">{link.error}</span>
            <Button size="sm" variant="outline" onClick={onNewCode}>Try again</Button>
          </div>
        )}
        {link?.ok && <Command link={link} onNewCode={onNewCode} />}
      </div>
    </>
  );
}

function Command({ link, onNewCode }: { link: Extract<NewLinkCode, { ok: true }>; onNewCode: () => void }) {
  const now = useNow();
  const left = now === null ? null : minutesLeft(link.expiresAt, now);
  const ranOut = now !== null && left === null;

  if (ranOut) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3">
        <span className="min-w-0 flex-1 basis-48 text-pretty">This code has run out. A new one works for 10 minutes.</span>
        <Button size="sm" onClick={onNewCode}>Make a new code</Button>
      </div>
    );
  }
  return (
    <>
      <CodeBlock size="sm">
        <CodeBlockContent wrap translate="no" role="group" aria-label="Command to run on the other computer">
          <WholeWords text={link.command} />
        </CodeBlockContent>
      </CodeBlock>
      {link.sample ? (
        <p className="text-pretty text-muted-foreground">
          This is the demo, so there&apos;s no code in it.{" "}
          <Link href="/sign-up" className="text-foreground underline underline-offset-4">Create an account</Link> to link a computer.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <p className="text-muted-foreground">
              The code in it works once{left !== null && `, for ${left} more ${left === 1 ? "minute" : "minutes"}`}.{" "}
              <button type="button" onClick={onNewCode} className="tap-target rounded-sm text-foreground underline underline-offset-4">New code</button>
            </p>
            <CopyCommand command={link.command} />
          </div>
          <Reach link={link} />
          <p className="flex items-center gap-2 border-t pt-4 text-muted-foreground">
            <Spinner className="size-4 shrink-0" aria-label="Waiting" />
            Waiting for the computer. It shows here once it&apos;s linked.
          </p>
        </>
      )}
    </>
  );
}

/** Wraps between words only, not at a hyphen in the code: some people type it over. */
function WholeWords({ text }: { text: string }) {
  return (
    <span>
      {text.split(" ").map((word, index) => (
        <Fragment key={index}>
          {index > 0 && " "}
          <span className="inline-block max-w-full">{word}</span>
        </Fragment>
      ))}
    </span>
  );
}

/** A server of your own may have an address another computer can't use. */
function Reach({ link }: { link: Extract<NewLinkCode, { ok: true }> }) {
  if (link.reach === "anywhere") return null;
  return (
    <Alert>
      <AlertDescription>
        {link.reach === "here-only"
          ? "This BotDesk runs at localhost, an address that works only on this computer. To link another one, give BotDesk an https address and open it there."
          : "Computers link only over https, and this BotDesk has a plain http address. Give it a certificate first."}
      </AlertDescription>
    </Alert>
  );
}
