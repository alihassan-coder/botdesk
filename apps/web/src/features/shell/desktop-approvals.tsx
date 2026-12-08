import { useEffect, useRef } from "react";
import { useApprovals, useBots, usePendingApprovalCount } from "@/data/store";
import type { Approval, Bot } from "@/data/types";
import { isDesktop, notifyOnDesktop, setDesktopWaitingCount, type DesktopNotice } from "@/lib/desktop";

/** Approvals already told about on this device, so a restart doesn't tell again. */
const TOLD_KEY = "botdesk.desktop.toldApprovals";
const TOLD_MAX = 200;

/**
 * In the desktop app (ADR 0031 §5): how many approvals wait, on the taskbar or Dock icon, and a
 * notification when an approval starts waiting, once per approval. Clicking it opens Approvals.
 * Renders nothing, and does nothing in a browser.
 */
export function DesktopApprovals() {
  const waiting = usePendingApprovalCount();
  const approvals = useApprovals();
  const bots = useBots();
  const told = useRef<Set<string> | null>(null);

  useEffect(() => setDesktopWaitingCount(waiting), [waiting]);
  // Signed out (or the shell left): nothing waits for this person any more.
  useEffect(() => () => setDesktopWaitingCount(0), []);

  useEffect(() => {
    if (!isDesktop()) return;
    const seen = (told.current ??= readTold());
    const fresh = approvals.filter((a) => a.status === "pending" && !seen.has(a.id));
    if (fresh.length === 0) return;
    for (const approval of fresh) seen.add(approval.id);
    saveTold(seen);
    notifyOnDesktop(approvalNotice(fresh, bots));
  }, [approvals, bots]);

  return null;
}

/** "Approval needed · Scout: Send email to Sara", or for several, who is waiting. */
export function approvalNotice(fresh: Approval[], bots: Bot[]): DesktopNotice {
  const botName = (id: string) => bots.find((b) => b.id === id)?.name ?? "A bot";
  if (fresh.length === 1) {
    const [approval] = fresh;
    return { title: "Approval needed", body: `${botName(approval.botId)}: ${approval.title}`, path: "/approvals" };
  }
  const names = [...new Set(fresh.map((a) => botName(a.botId)))];
  const who = names.length <= 2 ? names.join(" and ") : `${names.slice(0, 2).join(", ")} and ${names.length - 2} more`;
  return { title: `${fresh.length} approvals needed`, body: `${who} ${names.length === 1 ? "is" : "are"} waiting for your decision.`, path: "/approvals" };
}

function readTold(): Set<string> {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(TOLD_KEY) ?? "[]");
    return new Set(Array.isArray(saved) ? saved.filter((id): id is string => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

function saveTold(ids: Set<string>) {
  try {
    localStorage.setItem(TOLD_KEY, JSON.stringify([...ids].slice(-TOLD_MAX)));
  } catch {
    // Storage full or blocked: at worst an approval is told about again after a restart.
  }
}
