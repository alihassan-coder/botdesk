import { siApple, siLinux } from "simple-icons";
import type { DesktopSystem } from "@/lib/desktop-release";

/* Windows' own logo isn't in simple-icons (Microsoft asked for its marks to be removed): four panes stand in for it. */
const WINDOWS_PANES = "M3 3h8.4v8.4H3zM12.6 3H21v8.4h-8.6zM3 12.6h8.4V21H3zM12.6 12.6H21V21h-8.6z";

/** A system's mark (simple-icons, CC0), in the text's colour, so a visitor finds theirs at a glance. */
export function SystemIcon({ system, className }: { system: DesktopSystem; className?: string }) {
  const path = system === "windows" ? WINDOWS_PANES : system === "mac" ? siApple.path : siLinux.path;
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={className} fill="currentColor">
      <path d={path} />
    </svg>
  );
}
