/*
 * Chrome and Edge offer to install a web app with an event, once, soon after the page loads. It's kept here
 * until someone asks for it in Settings → Notifications; Safari and Firefox have no such event.
 */
interface InstallEvent extends Event {
  prompt(): Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

let offered: InstallEvent | null = null;
const listeners = new Set<() => void>();

function change(next: InstallEvent | null) {
  offered = next;
  listeners.forEach((notify) => notify());
}

if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault(); // no bar of the browser's own: we offer it where it makes sense
    change(event as InstallEvent);
  });
  window.addEventListener("appinstalled", () => change(null));
}

export function subscribeInstallPrompt(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export const canInstall = () => offered !== null;

/** The browser's own question. True when they said yes. The event works once, so the offer goes either way. */
export async function install(): Promise<boolean> {
  const event = offered;
  if (!event) return false;
  change(null);
  await event.prompt();
  return (await event.userChoice).outcome === "accepted";
}
