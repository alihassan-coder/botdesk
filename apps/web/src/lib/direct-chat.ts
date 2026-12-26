/**
 * The one chat you have with a bot here. A chat that began in Slack (ADR 0063) is with that bot too, but it's
 * about one thing, so it never stands in for this one.
 */
export function directChat<T extends { kind: "dm" | "group"; botId?: string | null; beganIn?: string | null }>(threads: T[], botId: string): T | undefined {
  return threads.find((thread) => thread.kind === "dm" && thread.botId === botId && !thread.beganIn);
}
