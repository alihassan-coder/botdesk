/*
 * The words of local agents (GLOSSARY.md: Local agent, Desktop, Local turn) as types, shaped like
 * the desktop routes of the API (docs/architecture/local-agents-contract.md and local-agents-tools-contract.md). No Electron here.
 */

export const AGENT_IDS = ["claude-code", "codex", "opencode", "antigravity", "copilot"] as const;
export type AgentId = (typeof AGENT_IDS)[number];

export function isAgentId(value: unknown): value is AgentId {
  return typeof value === "string" && (AGENT_IDS as readonly string[]).includes(value);
}

/** ready: installed, signed in, has models. signed_out: installed, needs sign-in. error: the check failed (`detail` says why). */
export type AgentStatus = "ready" | "signed_out" | "not_installed" | "error";

export interface AgentModel {
  id: string;
  name: string;
}

/** What the app found about one local agent on this computer: the API's `LocalAgentOut`. */
export interface DetectedAgent {
  id: AgentId;
  name: string;
  version: string | null;
  status: AgentStatus;
  /** At most 200 characters, or null. */
  detail: string | null;
  /** What to run in a terminal to sign in, or null. */
  signInCommand: string | null;
  /** An API key in the environment bills instead of the person's plan. */
  usesApiKey: boolean;
  /** At most 100, `default` first; [] unless ready. */
  models: AgentModel[];
}

/** A bot's security level, as the API names it. */
export type SecurityLevel = "read-only" | "ask-before-acting" | "autonomous" | "full-access";

/** One turn of a run, handed to this desktop: the API's `LocalTurnOut`. */
export interface LocalTurn {
  id: string;
  runId: string;
  orgId: string;
  threadId: string;
  bot: { id: string; name: string; handle: string };
  agent: string;
  model: string;
  instructions: string;
  prompt: string;
  resumeSessionId: string | null;
  /** This same turn was worked on before (a limit, a long wait, a closed app): it never starts over blindly. */
  continues: boolean;
  securityLevel: string;
  maxSeconds: number;
  createdAt: string;
}

/** What a tool call does; the server turns it into a risk class. */
export type StepKind = "read" | "edit" | "delete" | "move" | "search" | "execute" | "think" | "fetch" | "other";
/**
 * What the bots' browser is about to do (ADR 0058, 0064): open an address or search, read or press something, type, keep a
 * file, open an address that does something by that, or send what a page wants to send.
 */
export type BrowseStep = "site-open" | "site-read" | "site-type" | "site-save" | "site-final" | "site-send";
export const BROWSE_STEPS: readonly BrowseStep[] = ["site-open", "site-read", "site-type", "site-save", "site-final", "site-send"];
export const STEP_KINDS: readonly StepKind[] = ["read", "edit", "delete", "move", "search", "execute", "think", "fetch", "other"];

export type StepStatus = "running" | "succeeded" | "failed";

/** One line of the agent's own plan. */
export interface PlanStep {
  text: string;
  status: "pending" | "in_progress" | "completed";
}

export type TurnEvent =
  | { type: "text"; text: string }
  | { type: "step"; id: string; title: string; kind: StepKind | BrowseStep; status: StepStatus; detail?: string }
  | { type: "status"; text: string }
  /** The whole plan each time; no steps clears it. */
  | { type: "plan"; steps: PlanStep[] }
  /** The agent's session, as soon as it has one: a turn that's cut off goes on by continuing it. */
  | { type: "session"; id: string }
  /** The turn's last event: its agent was ended because it only waited, and goes on once that's decided. */
  | { type: "parked" };

/** A local agent's permission question, sent to the server's policy. */
export interface PermissionAsk {
  /** Unique per turn; asking again with the same id is the same question. */
  requestId: string;
  /** The agent's own tool name. */
  tool: string;
  kind: StepKind | BrowseStep;
  title: string;
  summary: string;
  input: Record<string, unknown>;
  /** The bots' browser as it was then, for the person who decides: a PNG in base64. Only sent with the first try. */
  picture?: string;
}

export interface PermissionAnswer {
  decision: "allow" | "deny" | "pending";
  approvalId: string | null;
  message: string | null;
  /** With "pending": better to end the agent and go on once a person has decided. */
  park: boolean;
  /** With "allow", in the bots' browser: the step may lead to other sites. A server from before this doesn't say. */
  mayLeaveSite: boolean;
}

/** A decision the agent acts on: the server's, or a deny when the turn ends first. */
export interface PermissionDecision {
  decision: "allow" | "deny";
  message?: string;
  /** In the bots' browser (PermissionAnswer). */
  mayLeaveSite?: boolean;
  /** It's allowed, and by no approval of a person: by how far they let the bot go, or a rule of theirs. */
  unasked?: boolean;
}

/** One of the bot's own tools, which run on the BotDesk server, as the agent sees it. */
export interface BotTool {
  name: string;
  title: string;
  description: string;
  inputSchema: Record<string, unknown>;
  readOnly: boolean;
}

/** The tools a turn may use, and the paragraph about them for the agent. */
export interface BotTools {
  tools: BotTool[];
  instructions: string;
  /** The ones this app does its half of (ADR 0057); null from a server before them, or when the bot has no Files. */
  files: BotFileTools | null;
  /** This server knows what to do with a browser on this computer that holds what pages send (ADR 0064), and the bot may use one. */
  browser: boolean;
}

/** The tools that move a file between this computer and BotDesk. */
export interface BotFileTools {
  tools: BotTool[];
  instructions: string;
  /** Of one file. */
  maxBytes: number;
}

/** One call of a bot's tool. The same `callId` is the same call: asking again never runs it twice. */
export interface BotToolCall {
  callId: string;
  name: string;
  arguments: Record<string, unknown>;
}

export type WaitingFor = "approval" | "teammate" | "running";

/** What the agent reads when a call is done. */
export interface BotToolResult {
  text: string;
  isError: boolean;
}

export type BotToolAnswer = ({ status: "done" } & BotToolResult) | { status: "pending"; waitingFor: WaitingFor; /** Better to end the agent and go on later. */ park: boolean };

export interface Usage {
  inputTokens: number;
  outputTokens: number;
}

export type TurnStatus = "succeeded" | "failed" | "cancelled";

/** The person's own plan ran out for now (ADR 0040): the server waits until the reset, then continues the session. */
export interface PlanLimit {
  /** ISO 8601; null when the agent doesn't say. */
  resetsAt: string | null;
  /** Which of the plan's limits it was. */
  name: "session" | "weekly" | "plan";
}

export interface TurnFinish {
  status: TurnStatus;
  reply: string;
  error: string | null;
  sessionId: string | null;
  usage: Usage | null;
  /** Only with "failed". */
  limit?: PlanLimit;
}

/** What the desktop app's server answers for `GET /desktop` and `PUT /desktop/agents` (only what the app reads). */
export interface DesktopOut {
  id: string;
  name: string;
}

/** The link to a desktop on the server, kept encrypted on this computer. The token never goes back to the page. */
export interface Link {
  desktopId: string;
  token: string;
  apiOrigin: string;
}

export type Connection = "off" | "connecting" | "online" | "offline" | "unlinked";

export interface ActiveTurn {
  id: string;
  botName: string;
  agent: string;
  startedAt: string;
}

/** What the page sees through `window.botdesk.localAgents` (never the token). */
export interface LocalAgentsState {
  /** The default desktop name, from os.hostname(). */
  computerName: string;
  platform: "win32" | "darwin" | "linux";
  appVersion: string;
  linked: boolean;
  desktopId: string | null;
  connection: Connection;
  folder: string;
  detecting: boolean;
  agents: DetectedAgent[];
  activeTurns: ActiveTurn[];
  /** False: the link lasts only until the app closes. */
  secureStorage: boolean;
  /** The bots' own browser was used here and keeps its sign-ins (ADR 0058). */
  browserKept: boolean;
  /** Sites where pages in it ask before they send anything, because someone said no to something or nobody agreed to it (ADR 0064). */
  asksOn: string[];
}
