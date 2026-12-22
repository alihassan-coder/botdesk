/** Under an answer that's finished but not here yet: another AI is looking at it, or the bot is fixing it (ADR 0041). */
export function CheckingLine({ state }: { state: "checking" | "fixing" }) {
  return (
    <p role="status" className="text-xs text-muted-foreground">
      {state === "checking" ? "Checking the work…" : "Fixing what the check found…"}
    </p>
  );
}
