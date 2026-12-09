import { useEffect, useState, useSyncExternalStore } from "react";
import { chipFromArchitecture, type DetectedSystem, detectSystem, type NavigatorHints } from "@/lib/detect-system";

type HighEntropy = { getHighEntropyValues?: (hints: string[]) => Promise<{ architecture?: string }> };

const subscribe = () => () => {};
const readSystem = (): DetectedSystem => detectSystem(navigator as unknown as NavigatorHints);
/** The server can't know the visitor's system: it renders the choice, and the browser fills it in. */
const unknownOnServer = (): undefined => undefined;

/**
 * The visitor's system (undefined until the browser says, so server and first render agree),
 * and on a Mac, its chip when the browser tells (Chromium only, asked once).
 */
export function useDetectedSystem(): { system: DetectedSystem | undefined; macChip: "arm64" | "x64" | null } {
  const system = useSyncExternalStore(subscribe, readSystem, unknownOnServer);
  const [macChip, setMacChip] = useState<"arm64" | "x64" | null>(null);

  useEffect(() => {
    if (system !== "mac") return;
    const data = (navigator as unknown as { userAgentData?: HighEntropy }).userAgentData;
    let current = true;
    data
      ?.getHighEntropyValues?.(["architecture"])
      .then(({ architecture }) => current && setMacChip(chipFromArchitecture(architecture)))
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [system]);

  return { system, macChip };
}
