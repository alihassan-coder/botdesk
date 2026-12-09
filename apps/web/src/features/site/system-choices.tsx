"use client";

import { useState, useSyncExternalStore } from "react";
import type { DesktopRelease, DesktopSystem } from "@/lib/desktop-release";
import { SYSTEM_ORDER } from "./desktop-systems";
import { SystemColumn } from "./system-column";
import { useDetectedSystem } from "./use-detected-system";

const subscribeToHash = (onChange: () => void) => {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
};
const readHash = () => window.location.hash.slice(1);
const noHashOnServer = () => "";

/**
 * Every system side by side (stacked on narrow screens), the visitor's own marked once the browser
 * says which it is. Its install steps start open, as do those of a system the address points at
 * (/downloads#linux); the visitor opens and closes the rest.
 */
export function SystemChoices({ release }: { release: DesktopRelease | null }) {
  const { system } = useDetectedSystem();
  const hash = useSyncExternalStore(subscribeToHash, readHash, noHashOnServer);
  const [toggled, setToggled] = useState<Partial<Record<DesktopSystem, boolean>>>({});

  return (
    <div className="grid gap-6 lg:grid-cols-3 lg:gap-y-0">
      {SYSTEM_ORDER.map((each) => (
        <SystemColumn
          key={each}
          system={each}
          release={release}
          here={system === each}
          stepsOpen={toggled[each] ?? (system === each || hash === each)}
          onStepsOpenChange={(open) => setToggled((current) => (current[each] === open ? current : { ...current, [each]: open }))}
        />
      ))}
    </div>
  );
}
