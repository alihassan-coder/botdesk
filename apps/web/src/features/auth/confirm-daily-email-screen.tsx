"use client";

import { actions } from "@/data/store";
import { EmailLinkScreen } from "./email-link-screen";

const WORDS = {
  title: "Get the daily email here?",
  text: "Once a day: what your bots did, what needs you and what didn't work. If you didn't ask for it, close this page and you won't get it.",
  button: "Yes, send it to me",
  doneTitle: "Your daily email is on its way",
  doneText: "It comes at the time you picked, on days when something happened. Every email has a link that stops them.",
};

/** /confirm-daily-email/[token] — the link we send to an address before the first daily email, signed in or not. */
export function ConfirmDailyEmailScreen({ token }: { token: string }) {
  return <EmailLinkScreen words={WORDS} act={() => actions.confirmDailyEmail(token)} />;
}
