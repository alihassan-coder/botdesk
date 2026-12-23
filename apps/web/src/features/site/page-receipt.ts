import type { ReceiptState } from "@/data/types";
import { LINKS } from "./links";

/*
 * The page's receipt for itself. A confirmed line names the file that makes it true and the words
 * that must be in it, and page-receipt.test.ts looks them up on every change. The site only goes out
 * when the tests pass (ADR 0034), so a line that stops being true stops the site, not just the test.
 */

export interface PageClaim {
  state: ReceiptState;
  title: string;
  detail: string;
  /** What the test reads: a file in the repository, and what it has to say. */
  proof?: { file: string; says: RegExp[] };
}

export const PAGE_RECEIPT: PageClaim[] = [
  {
    state: "not_confirmed",
    title: "Globex, Vicky and the $80",
    detail: "We made them up. The way the bots ask, work and get checked is real.",
  },
  {
    state: "confirmed",
    title: "Free and open source",
    detail: "The license is MIT, and the project's own rules say there are no paid plans.",
    proof: { file: "docs/adr/0008-free-and-open-source.md", says: [/MIT and free forever/, /No paid plans/] },
  },
  {
    state: "confirmed",
    title: "Works with Claude Code, Codex and OpenCode",
    detail: "The desktop app knows how to work with each of the three.",
    proof: {
      file: "apps/desktop/src/local-agents/agents/registry.ts",
      says: [/createClaudeCodeAdapter\(/, /createCodexAdapter\(/, /id: "opencode"/],
    },
  },
  {
    state: "confirmed",
    title: "A new bot asks first",
    detail: "Every bot starts at “Ask before acting” unless someone on your team picks something else.",
    proof: { file: "apps/api/src/models/bot.py", says: [/security_level.*default="ask-before-acting"/] },
  },
  {
    state: "confirmed",
    title: "Five yeses on two days before it may ask",
    detail: "The setting is 10 on 3 days, and half of that for small things like a draft.",
    proof: { file: "apps/api/src/core/config.py", says: [/promotion_approvals: int = Field\(default=10/, /promotion_days: int = Field\(default=3/] },
  },
  {
    state: "confirmed",
    title: "It looks in your Sent folder itself",
    detail: "After a bot sends an email, BotDesk asks Gmail for it. No AI has a say in that.",
    proof: { file: "plugins/gmail/src/botdesk_gmail/confirm.py", says: [/"SENT" not in/, /BotDesk found it in Gmail's Sent folder\./] },
  },
  {
    state: "unchecked",
    title: "You'll like it",
    detail: "Only you can check that one.",
  },
];

/** Where a claim can be read on GitHub. */
export const proofLink = (file: string) => `${LINKS.github}/blob/main/${file}`;
