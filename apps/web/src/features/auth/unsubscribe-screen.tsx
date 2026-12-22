"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { actions, type ActionResult } from "@/data/store";

/** /unsubscribe/[token] — opening the link in the daily email stops it, signed in or not. */
export function UnsubscribeScreen({ token }: { token: string }) {
  const [result, setResult] = useState<ActionResult | null>(null);
  const [tries, setTries] = useState(0);

  useEffect(() => {
    let left = false;
    // Asked twice (React's development double effects, a second click) it's still just off.
    void actions.stopDailyEmail(token).then((answer) => {
      if (!left) setResult(answer);
    });
    return () => {
      left = true;
    };
  }, [token, tries]);

  return (
    <div className="flex flex-col gap-6" aria-live="polite">
      {result === null ? (
        <Said title="Stopping the daily email…" />
      ) : result.ok ? (
        <Said title="The daily email is off" text="You won't get it any more. You can switch it on again in Settings, under Notifications." />
      ) : (
        <>
          <Said title="The daily email is still on" text={result.error} />
          <Button
            className="w-fit"
            onClick={() => {
              setResult(null);
              setTries(tries + 1);
            }}
          >
            Try again
          </Button>
        </>
      )}
      <Link href="/home" className="w-fit text-sm text-muted-foreground hover:text-foreground">Open BotDesk</Link>
    </div>
  );
}

function Said({ title, text }: { title: string; text?: string }) {
  return (
    <div>
      <h1 className="text-3xl font-semibold tracking-tight text-balance">{title}</h1>
      {text && <p className="mt-2 text-muted-foreground">{text}</p>}
    </div>
  );
}
