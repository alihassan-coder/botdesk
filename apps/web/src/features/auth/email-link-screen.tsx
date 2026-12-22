"use client";

import { useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { ActionResult } from "@/data/store";

export interface EmailLinkWords {
  title: string;
  text: string;
  button: string;
  doneTitle: string;
  doneText: string;
}

/**
 * The page behind a link in an email: it says what the link does and waits for a click. Opening it does
 * nothing, because mail apps and virus scanners open links too.
 */
export function EmailLinkScreen({ words, act }: { words: EmailLinkWords; act: () => Promise<ActionResult> }) {
  const [state, setState] = useState<{ step: "asking" | "sending" | "done"; problem?: string }>({ step: "asking" });

  async function go() {
    setState({ step: "sending" });
    const result = await act();
    setState(result.ok ? { step: "done" } : { step: "asking", problem: result.error });
  }

  const done = state.step === "done";
  return (
    <div className="flex flex-col gap-6">
      <div aria-live="polite">
        <h1 className="text-3xl font-semibold tracking-tight text-balance">{done ? words.doneTitle : words.title}</h1>
        <p className="mt-2 text-muted-foreground">{done ? words.doneText : words.text}</p>
      </div>
      {state.problem && <p role="alert" className="text-sm text-destructive">{state.problem}</p>}
      {!done && (
        <Button className="w-fit" disabled={state.step === "sending"} onClick={() => void go()}>
          {state.step === "sending" && <Spinner />} {words.button}
        </Button>
      )}
      <Link href="/home" className="w-fit text-sm text-muted-foreground hover:text-foreground">Open BotDesk</Link>
    </div>
  );
}
