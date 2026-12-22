"use client";

import { actions } from "@/data/store";
import { EmailLinkScreen } from "./email-link-screen";

const WORDS = {
  title: "Stop the daily email?",
  text: "It tells you once a day what your bots did.",
  button: "Stop the daily email",
  doneTitle: "The daily email is off",
  doneText: "You won't get it any more. You can switch it on again in Settings, under Notifications.",
};

/** /unsubscribe/[token] — the link at the bottom of the daily email, signed in or not. */
export function UnsubscribeScreen({ token }: { token: string }) {
  return <EmailLinkScreen words={WORDS} act={() => actions.stopDailyEmail(token)} />;
}
