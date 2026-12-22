import { useDefaultModel } from "@/data/store";

export const ORG_DEFAULT = "Organization default";

/** What a bot without a model of its own says it uses: "Organization default · Gemini Helium" (ADR 0042). */
export function useOrgDefaultLabel(): string {
  const today = useDefaultModel();
  return today ? `${ORG_DEFAULT} · ${today.name}` : ORG_DEFAULT;
}
