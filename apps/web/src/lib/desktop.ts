/*
 * The desktop app (apps/desktop, ADR 0031) opens this web app in its window and adds a small
 * bridge, `window.botdesk`. This is the only module that touches it. In a normal browser there is
 * no bridge and every function here does nothing.
 */

/** What the desktop app shows for the page: a notification that opens `path` when clicked. */
export interface DesktopNotice {
  title: string;
  body: string;
  /** A page of this app, like "/approvals". */
  path: string;
}

interface DesktopBridge {
  isDesktop: true;
  version: string;
  notify(notice: DesktopNotice): void;
  setWaitingCount(count: number): void;
}

/** The desktop app's own limits (apps/desktop/src/rules.ts): longer text is refused there, so it's cut here. */
const TITLE_MAX = 120;
const BODY_MAX = 400;
const COUNT_MAX = 999;

function bridge(): DesktopBridge | null {
  if (typeof window === "undefined") return null;
  const candidate = (window as { botdesk?: Partial<DesktopBridge> }).botdesk;
  return candidate?.isDesktop === true && typeof candidate.notify === "function" && typeof candidate.setWaitingCount === "function"
    ? (candidate as DesktopBridge)
    : null;
}

/** True inside the BotDesk desktop app. */
export function isDesktop(): boolean {
  return bridge() !== null;
}

/** A system notification from the desktop app. Nothing in a browser. */
export function notifyOnDesktop(notice: DesktopNotice): void {
  bridge()?.notify({ title: cut(notice.title, TITLE_MAX), body: cut(notice.body, BODY_MAX), path: notice.path });
}

/** How many approvals wait, on the taskbar or Dock icon and the tray. Nothing in a browser. */
export function setDesktopWaitingCount(count: number): void {
  bridge()?.setWaitingCount(Math.min(COUNT_MAX, Math.max(0, Math.floor(count) || 0)));
}

function cut(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1).trimEnd()}…`;
}
