/**
 * Domain types for the BotDesk web UI.
 *
 * These mirror the data model in docs/architecture/high-level.md §8 and will move to
 * `packages/contract` once the API exists. Screens import types from here and data
 * from `@/data/store`, never from `@/data/mock`, so swapping the mock for the real
 * SDK touches one file.
 */

export type ID = string;
export type ISODate = string;

export type RiskClass =
  | "read"
  | "write-internal"
  | "write-external"
  | "external-send"
  | "spend"
  | "destructive"
  | "credential";

export type PolicyDecision = "auto" | "ask" | "deny";

/** Strictest first. "full-access" never asks (ADR 0030): only a person gives it to a bot. */
export type SecurityLevel = "read-only" | "ask-before-acting" | "autonomous" | "full-access";

export interface User {
  id: ID;
  name: string;
  email: string;
  handle: string;
  avatarUrl?: string;
  role: "owner" | "admin" | "member";
  presence: "online" | "away" | "offline";
}

/** An invite to join the org that hasn't been accepted yet. Admins can revoke it. */
export interface Invitation {
  id: ID;
  email: string;
  role: "admin" | "member";
  createdAt: string;
  expiresAt: string;
}

export interface Org {
  id: ID;
  name: string;
  slug: string;
  /** The security level a new bot starts at (never above the ceiling). Owners and admins change it in Settings → Security. */
  defaultSecurityLevel: SecurityLevel;
  /** The ceiling: no bot here acts above this level, whatever its own (ADR 0004). Starts at "autonomous"; "full-access" = no ceiling, owners only (ADR 0030). */
  maxSecurityLevel: SecurityLevel;
  /** Bots also read a short summary of a chat's messages older than the last 30 (ADR 0019). On by default. */
  historySummaries: boolean;
  /** Messages older than this many days are deleted every night (ADR 0019); null keeps them forever. */
  historyRetentionDays: HistoryRetentionDays | null;
}

/** How long an organization keeps chat messages, in days (Settings → Organization's Chat history). */
export type HistoryRetentionDays = 30 | 90 | 180 | 365;

/** An organization you belong to, with your role in it: what the org switcher lists. */
export interface Membership extends Org {
  role: User["role"];
}

export type BotStatus = "idle" | "working" | "waiting-approval" | "sleeping" | "error";

export type BotAvatarColor =
  | "indigo"
  | "violet"
  | "sky"
  | "emerald"
  | "amber"
  | "rose"
  | "orange"
  | "slate";

export interface Bot {
  id: ID;
  name: string;
  handle: string;
  role: string;
  description: string;
  avatarColor: BotAvatarColor;
  isChief?: boolean;
  status: BotStatus;
  statusText?: string;
  modelId: ID;
  /** Answers instead when the model's provider is down, busy or over its limit, for the rest of that task. "" or none: no backup. */
  backupModelId?: ID;
  /** Its own limits per task: model steps and minutes. None (or 0): the server's. Owners and admins set them. */
  maxSteps?: number | null;
  maxMinutes?: number | null;
  securityLevel: SecurityLevel;
  computerMode: "own" | "shared" | "none";
  connectionIds: ID[];
  instructions: string;
  createdAt: ISODate;
  /** What the bot may spend in a calendar month (UTC). 0 = no limit. */
  monthlyBudgetUsd: number;
  spentThisMonthUsd: number;
  /** Off: the bot neither recalls nor saves memories. What it already remembers stays until forgotten. */
  memoryEnabled: boolean;
  /** What it works on besides apps (ADR 0020): Files and a browser, or Files and its own cloud computer. */
  computer: BotComputer;
}

/** "browser": Files and a browser (the default). "cloud": Files and its own cloud computer, with a shell and a screen. */
export type BotComputer = "browser" | "cloud";

export type ThreadKind = "dm" | "group";

export interface Participant {
  type: "user" | "bot";
  id: ID;
}

export interface Thread {
  id: ID;
  kind: ThreadKind;
  title: string;
  /** For DMs, the bot this thread is with. */
  botId?: ID;
  /** Groups: the bot that answers a message that @mentions no bot (ADR 0009). None: nobody does. */
  leadBotId?: ID;
  /** Who started the chat. A group's creator, owners and admins may change its lead. */
  createdBy?: ID;
  participants: Participant[];
  lastMessageAt: ISODate;
  lastMessagePreview: string;
  unread: number;
  pinned?: boolean;
}

/* ---------- Message parts (the cards inside a chat) ---------- */

export interface TextPart {
  type: "text";
  text: string;
}

/**
 * Sent with a slash command (`/summarize the dates`): the message's text is what was typed, and
 * this part tells the bot which command it is. Nothing of it is shown; the text shows the command.
 */
export interface SlashCommandPart {
  type: "slash-command";
  name: string;
  args: string;
}

export interface ReasoningPart {
  type: "reasoning";
  text: string;
  durationSec: number;
}

export interface WorkLogPart {
  type: "work-log";
  title: string;
  /** `active`: the step the bot is on now (a bot's plan, `update_plan`). */
  items: { label: string; detail?: string; done: boolean; active?: boolean }[];
}

export interface ComputerTaskPart {
  type: "computer-task";
  title: string;
  app: string;
  status: "running" | "done" | "needs-takeover" | "failed";
  progress?: number;
  stepCount: number;
}

export interface ApprovalPart {
  type: "approval";
  approvalId: ID;
}

/**
 * A tool the bot used while replying: "Used Send email · done". Shown live from the run's
 * events, and saved in the reply (after the call's approval card, if it asked), so a
 * reloaded chat shows the same lines.
 */
export interface ToolCallPart {
  type: "tool-call";
  toolExecutionId: ID;
  /** Plugin id + tool name, like "demo.send_email". */
  tool: string;
  /** `unknown`: it failed after it may have been done (an email that may be out); its run waits for a person. */
  status: "running" | "succeeded" | "failed" | "denied" | "unknown";
  error?: string;
  /**
   * Kept for the cloud computer's tools only (`computer.*`), whose cards show them: what it was
   * asked to do (a command) and what came back (its output, a preview's URL).
   */
  args?: Record<string, unknown>;
  result?: unknown;
}

export interface QuestionPart {
  type: "question";
  question: string;
  options: string[];
  answered?: string;
}

export interface RoutineCreatedPart {
  type: "routine-created";
  routineId: ID;
  name: string;
}

/**
 * A file in a message: one a person attached (uploaded to Files first, then sent by id) or one a
 * bot shared. It lives in a bot's folder, or the shared one without `botId`. `useFileUrl` says where it opens.
 */
export interface FilePart {
  type: "file";
  fileId: ID;
  botId?: ID;
  /** Inside the folder: "chat/report.pdf". */
  path: string;
  contentType: string;
  sizeBytes: number;
}

/** Where a handed-off Task is (ADR 0014). `queued` and `working` are open; the rest are final. */
export type TaskStatus = "queued" | "working" | "done" | "failed" | "cancelled";

/**
 * One bot handing a Task to a teammate (`team.handoff`). The card lives in the handing-off
 * bot's message and changes in place as the Task moves on (`task_updated`).
 */
export interface HandoffPart {
  type: "handoff";
  taskId: ID;
  fromBotId: ID;
  toBotId: ID;
  task: string;
  status: TaskStatus;
  /** The owner's reply, once the Task is done: the card links to it. */
  resultMessageId?: ID;
  /** The first 280 characters of the result, whitespace collapsed. */
  resultPreview?: string;
  /** Why it failed or was cancelled. */
  error?: string;
  errorCode?: "budget" | "timeout" | "stopped";
}

export type MessagePart =
  | TextPart
  | ReasoningPart
  | WorkLogPart
  | ComputerTaskPart
  | ApprovalPart
  | ToolCallPart
  | QuestionPart
  | RoutineCreatedPart
  | FilePart
  | HandoffPart
  | SlashCommandPart;

export interface Message {
  id: ID;
  threadId: ID;
  author: Participant | { type: "system"; id: "system" };
  parts: MessagePart[];
  createdAt: ISODate;
  mentions?: Participant[];
  status?: "streaming" | "complete" | "error";
  /** Why it failed, when `status` is "error": a reply that broke off, or a message that wasn't sent. */
  error?: string;
  /**
   * "budget": the bot or the org reached its monthly budget, so the chat offers a way to raise it.
   * "limit": the run used its steps or its time, so the chat offers to carry on.
   */
  errorCode?: "budget" | "limit";
  /** API only: the run that stopped at its limit here, which Continue picks up where it stopped. */
  stoppedRunId?: ID;
  reactions?: { emoji: string; count: number }[];
  /** Sent with "send now": the bot that was working read it at its next step (ADR 0022). Known while the chat is open. */
  readWhileWorking?: boolean;
}

/* ---------- Approvals ---------- */

export type ApprovalStatus = "pending" | "approved" | "edited" | "denied" | "expired";

/** The JSON Schema of a tool's arguments: enough of it to build an edit form. */
export interface ArgsSchema {
  type?: "object";
  properties?: Record<string, ArgSchema>;
  required?: string[];
}

export interface ArgSchema {
  type?: "string" | "number" | "integer" | "boolean";
  title?: string;
  description?: string;
  enum?: (string | number)[];
  format?: string;
  minLength?: number;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
  default?: unknown;
  /** Optional arguments: `[{type: "string"}, {type: "null"}]`. */
  anyOf?: (ArgSchema | { type: "null" })[];
}

/**
 * How far back the Approvals page has loaded its history (all bots, or one): `hasMore` while older
 * ones may be left; `before`/`beforeId` (the last one loaded) is where the next page starts.
 */
export interface ApprovalHistory {
  hasMore: boolean;
  loading: boolean;
  error?: string;
  before?: string;
  beforeId?: string;
}

export interface Approval {
  id: ID;
  botId: ID;
  threadId: ID;
  /** The paused run. Mock approvals have none. */
  runId?: ID;
  /** Plugin id + tool name, like "computer.run". Mock approvals have none. */
  tool?: string;
  riskClass: RiskClass;
  title: string;
  summary: string;
  /** Why the policy asked, e.g. "level=Ask before acting · risk=external-send · tainted=no → ask". */
  reason?: string;
  /** The run had read outside content (an email, a web page) before asking. */
  tainted?: boolean;
  /** The exact action, as label/value rows. */
  preview: { label: string; value: string }[];
  /** What the bot asked for, and the schema the Edit form is built from. */
  args?: Record<string, unknown>;
  argsSchema?: ArgsSchema | null;
  /** What was approved: the edited arguments after an edit. */
  finalArgs?: Record<string, unknown> | null;
  connectionId?: ID;
  status: ApprovalStatus;
  requestedAt: ISODate;
  expiresAt?: ISODate;
  decidedBy?: ID;
  /** The decider's name, for people the store doesn't know (say, someone who left). */
  decidedByName?: string;
  decidedAt?: ISODate;
  /** What "Always allow" would save while approving (ADR 0026). Absent when no rule may cover this call. */
  alwaysAllow?: AlwaysAllowOffer;
  /**
   * A local agent's question (ADR 0033): which desktop and tool asked. Such an approval can only be
   * approved or denied, never edited or always allowed.
   */
  desktop?: ApprovalDesktop;
  /** What the person who denied it said was wrong. The bot reads it too. */
  note?: string;
  /** While it waits: what people decided about this kind of action before (ADR 0041). */
  record?: ApprovalRecord;
  /** Once decided: what the bot asks you now, your answer, or what the decision took back (ADR 0041). */
  promotion?: Promotion;
}

export interface Person {
  id: ID;
  name: string;
}

/** The record behind a waiting card's quiet line: "You've approved 7 of these in a row". */
export interface ApprovalRecord {
  approvedInARow: number;
  /** You approved every one of them. */
  approvedByYou: boolean;
  /** The latest decision about this kind of action. `note` and `by` only when it was in this chat. */
  last?: { status: Exclude<ApprovalStatus, "pending" | "expired">; note?: string; by?: Person };
}

/**
 * A Promotion (GLOSSARY.md): a bot asking to do one kind of action by itself, or losing that.
 * "offered" is a question, "lost" can be given back, "never" can be let go of, each with an answer
 * from someone who may (`canAnswer`). "accepted" means an approval rule lets it.
 */
export interface Promotion {
  id: ID;
  botId: ID;
  status: "offered" | "accepted" | "not-yet" | "never" | "withdrawn" | "lost" | "setback";
  /** The tool's title, like "Draft an email". */
  title: string;
  /** Only commands that start with these words. */
  commandPrefix?: string;
  accountLabel?: string;
  /** How many approvals in a row it asked with. */
  approvals: number;
  approvedByYou: boolean;
  /** Approvals in a row before it brings this up again after "not yet". */
  asksAgainAfter: number;
  stillAsksWhenTainted: boolean;
  /** Why it was taken back ("asked": a person had it ask again), and in someone's words what was wrong. */
  reason?: "denied" | "edited" | "undone" | "found-wrong" | "asked";
  detail?: string;
  settledBy?: Person;
  settledAt?: ISODate;
  canAnswer: boolean;
}

export type PromotionAnswer = "yes" | "not-yet" | "never";

/** Why a kind of action always asks: a fixed limit, or a person's "never". */
export type AlwaysAsks = "spend" | "destructive" | "credential" | "acts-for-you" | "websites" | "outside" | "not-earned" | "never";

/** Where a bot stands with one kind of action: a tool on one account, or commands that start the same way. */
export interface ActionKind {
  key: string;
  state: "by-itself" | "asks-again" | "on-its-way" | "always-asks";
  title: string;
  commandPrefix?: string;
  accountLabel?: string;
  /** "by-itself": the approval rule (GLOSSARY.md) that lets it, since when, and who saved it. */
  since?: ISODate;
  ruleId?: ID;
  savedBy?: Person;
  /** You may have it ask again: owners, admins and whoever saved the rule. */
  canRemove: boolean;
  stillAsksWhenTainted: boolean;
  /** "on-its-way": approvals in a row of those it needs, on how many different days. */
  approvedInARow: number;
  approvalsNeeded: number;
  days: number;
  daysNeeded: number;
  why?: AlwaysAsks;
  /** "asks-again" and a person's "never": what was said, to give back or let go of. */
  promotion?: Promotion;
}

export interface LatestDecision {
  approvalId: ID;
  threadId: ID;
  title: string;
  summary: string;
  status: Exclude<ApprovalStatus, "pending">;
  note?: string;
  by?: Person;
  decidedAt?: ISODate;
}

/** A bot's record as an employee (ADR 0041), worked out from its approvals and approval rules. */
export interface BotTrust {
  /** The security level that applies now: at "read-only" and "full-access" it never asks. */
  level: SecurityLevel;
  /** The one thing it asks you now. */
  question?: Promotion;
  kinds: ActionKind[];
  /** What always asks at this level, whatever its record. */
  limits: AlwaysAsks[];
  counts: { approved: number; edited: number; denied: number; expired: number };
  /** In chats you're in. */
  latest: LatestDecision[];
}

/** A bot's record as loaded: the last one stays while a newer one is on its way. */
export interface BotTrustLoad {
  loading: boolean;
  record?: BotTrust;
  error?: string;
}

/** The desktop and local agent behind an approval: "On Ali's PC · Claude Code". */
export interface ApprovalDesktop {
  id: ID;
  name: string;
  agent: string;
  agentName: string;
}

/** "Always allow" on a card: the whole tool, or (for a command tool) the commands that start with `commandPrefix`. */
export interface AlwaysAllowOffer {
  /** A narrow suggestion: the command's first words, up to its first flag. You can change it. */
  commandPrefix?: string;
  /** In a run that read outside content, this tool counts as sending something out, so it asks anyway. */
  stillAsksWhenTainted: boolean;
}

/** Approve and always allow: for a command tool, the words its commands start with. */
export interface RememberRule {
  commandPrefix?: string;
}

/* ---------- Integrations (plugins) ---------- */

/** A tool a plugin on the server gives bots, with the risk that decides whether it asks first. */
export interface PluginTool {
  /** Full name, as on approval cards: "demo.send_email". */
  name: string;
  title: string;
  description: string;
  risk: RiskClass;
}

/** A plugin the API server loaded: built in, so there's nothing to connect. */
export interface Plugin {
  id: ID;
  name: string;
  version: string;
  description: string;
  tools: PluginTool[];
}

/** The server's plugins as last loaded. API only: the demo shows its mock connectors instead. */
export interface PluginList {
  status: "loading" | "ready" | "error";
  items: Plugin[];
}

/* ---------- Connections on the API (ADR 0010): connectors, accounts, each bot's tools ---------- */

/** How a connector's accounts are authorised. Null: it needs no account. */
export type AccountAuthType = "oauth2" | "api_key" | null;

/** A plugin as Connect apps lists it (GET /connectors). */
export interface ServerConnector {
  id: ID;
  name: string;
  description: string;
  version: string;
  authType: AccountAuthType;
  /** "not-configured": the server has no OAuth client for it yet (see the self-hosting guide). */
  setup: "ready" | "not-configured";
  /** OAuth access levels to choose between ("read", "full"); empty for the rest. */
  accessLevels: string[];
  defaultAccess: string | null;
  tools: PluginTool[];
}

/**
 * One tool of an MCP server, as its snapshot pinned it. `name` is BotDesk's ("mcp-1a2b3c4d.search_issues").
 * `state`: approved (offered when `enabled`), changed / pending (waits for an admin's review), removed.
 */
export interface McpTool {
  name: string;
  serverName: string;
  title: string | null;
  description: string | null;
  inputSchema: Record<string, unknown>;
  outputSchema: Record<string, unknown> | null;
  /** The server's own claims (readOnlyHint…): shown, never trusted. */
  annotations: Record<string, unknown>;
  state: "approved" | "changed" | "pending" | "removed";
  enabled: boolean;
  risk: McpToolRisk;
  /** For a changed tool: what an admin approved before (the drift diff compares it with now). */
  previous: McpToolDefinition | null;
}

/** The parts of an MCP tool its hash covers, as an admin last approved them. */
export interface McpToolDefinition {
  title: string | null;
  description: string | null;
  inputSchema: Record<string, unknown> | null;
  outputSchema: Record<string, unknown> | null;
}

/** The risks an admin may give an MCP tool on the review screen (never below read). */
export type McpToolRisk = "read" | "write-internal" | "write-external" | "external-send" | "destructive";

/** One tool's choice on the review screen. */
export interface McpToolChoice {
  serverName: string;
  enabled: boolean;
  risk: McpToolRisk;
}

/**
 * A remote MCP server an owner or admin added (ADR 0012). It is the plugin `pluginId`: bots get
 * its tools in their Tools tab. Its header key never comes back from the API.
 */
export interface McpServer {
  id: ID;
  pluginId: string;
  name: string;
  url: string;
  authKind: "none" | "header" | "oauth";
  authHeader: string | null;
  status: "active" | "unreachable" | "needs_sign_in" | "needs_reconnect";
  statusReason: string | null;
  tools: McpTool[];
  /** Sent back with the review, so a change in between isn't approved unseen. */
  toolsHash: string;
  /** Changed, new or removed tools waiting for the review ("Tools changed"). */
  toolsChanged: number;
  lastCheckedAt: string | null;
  /** The server's own icon from its MCP handshake, as a data:image URI; null when it has none. */
  iconUrl: string | null;
}

export interface McpServerList {
  status: "loading" | "ready" | "error";
  items: McpServer[];
}

/** Adding an MCP server: an API key (sent once in the named header), or OAuth sign-in with an optional pre-registered client. */
export interface McpServerInput {
  name: string;
  url: string;
  apiKeyHeader?: string;
  apiKeyValue?: string;
  signIn?: boolean;
  oauthClientId?: string;
  oauthClientSecret?: string;
}

export interface ServerConnectorList {
  status: "loading" | "ready" | "error";
  items: ServerConnector[];
}

/** Whose account a connection is. */
export type ConnectionOwnerKind = "member" | "bot" | "org";
export type ConnectionOwner = { kind: "member" } | { kind: "bot"; botId: ID } | { kind: "org" };

/** One authorised account on one connector. Never carries its credential. */
export interface AccountConnection {
  id: ID;
  connectorId: ID;
  ownerKind: ConnectionOwnerKind;
  ownerUserId: ID | null;
  ownerBotId: ID | null;
  authType: "oauth2" | "api_key";
  accountLabel: string;
  scopes: string[];
  status: "active" | "needs_reconnect" | "revoked";
  statusReason: string | null;
  createdAt: ISODate;
  lastUsedAt: ISODate | null;
}

export interface AccountConnectionList {
  status: "loading" | "ready" | "error";
  items: AccountConnection[];
}

/** One plugin in a bot's Tools tab: on or off, and the account it works through. */
export interface BotToolPlugin {
  pluginId: ID;
  name: string;
  description: string;
  authType: AccountAuthType;
  enabled: boolean;
  connectionId: ID | null;
  tools: PluginTool[];
  /** Things in the app the bot can react to ("React to new email"). API mode only. */
  triggers?: BotTrigger[];
  /** An MCP server's extras (API mode only; null for other plugins). */
  mcp?: BotToolMcp | null;
  /** About how many tokens its tools add to every message of a bot that has it on (API mode only). */
  promptTokens?: number;
  /** The bot has more tools than fit in a message, so this plugin's come only when it looks them up (ADR 0024). */
  onDemand?: boolean;
}

/** What a bot's Tools tab says about an MCP server besides the tools it offers (ADR 0012). */
export interface BotToolMcp {
  /** Changed or new tools no bot gets until an owner or admin approves them (Review tools). */
  toolsWaiting: number;
  /** Why its tools may not work now ("Needs signing in again: …"), or null. */
  problem: string | null;
  /** It uses the organization's key or sign-in, so only owners and admins switch it on or off. */
  orgAccount: boolean;
}

/** One of a plugin's triggers for this bot. When on, its events come to the DM of whoever switched it on. */
export interface BotTrigger {
  name: string;
  title: string;
  description: string;
  enabled: boolean;
  subscriberId: ID | null;
  /** Why the last check did nothing ("Paused: … needs reconnecting"), or null. */
  problem: string | null;
}

export interface BotTools {
  status: "loading" | "ready" | "error";
  plugins: BotToolPlugin[];
}

/** A change to one plugin of a bot (only the plugins sent change). */
export interface BotToolChange {
  pluginId: ID;
  enabled: boolean;
  connectionId: ID | null;
}

export interface ConnectorTool {
  name: string;
  description: string;
  risk: RiskClass;
}

/** What a plugin manifest declares. Gmail is the first; the shape scales to hundreds. */
export interface Connector {
  id: ID;
  name: string;
  publisher: string;
  category: "email" | "calendar" | "chat" | "dev" | "docs" | "crm" | "finance" | "mcp";
  description: string;
  authType: "oauth2" | "api-key" | "browser-login" | "none";
  tools: ConnectorTool[];
  triggers: string[];
  available: boolean;
}

export interface Connection {
  id: ID;
  connectorId: ID;
  account: string;
  owner: "user" | "org";
  status: "connected" | "expired" | "error";
  connectedAt: ISODate;
}

/* ---------- Routines, models, usage, memory ---------- */

export interface Routine {
  id: ID;
  /** Empty when its bot was removed (API): the routine stays, switched off, saying why. */
  botId: ID;
  name: string;
  /** What it does. On the API: the instructions the bot follows each time. */
  description: string;
  /** The schedule in words: "Weekdays at 7 AM". */
  schedule: string;
  source: "recording" | "chat" | "edit";
  /** The demo's step list. API routines have none: `description` says what to do. */
  steps: string[];
  lastRunAt?: ISODate;
  lastOutcome?: "success" | "failed" | "needs-approval" | "running" | "skipped";
  enabled: boolean;
  /* API only. */
  /** 5 fields (minute hour day month weekday), read in `timezone`. */
  cron?: string;
  /** IANA, e.g. "Asia/Karachi": its creator's when they saved it. */
  timezone?: string;
  nextRunAt?: ISODate;
  createdBy?: ID;
  /** Why BotDesk switched it off (its bot was removed, or its creator left). */
  disabledReason?: string;
  /** True when the API doesn't show you what it does (someone else's, and you're a member). */
  instructionsHidden?: boolean;
}

/** A model a bot can use, from a connected provider's live list. */
export interface Model {
  /** "provider:model", e.g. "anthropic:claude-opus-5-5" or "custom-<id>:llama3.2:latest". What a bot's modelId holds. */
  id: ID;
  /** The provider's id: "anthropic", "openai", "gemini", "openrouter", "groq" or "custom-<id>". */
  provider: string;
  name: string;
  contextWindow?: number;
  /** US dollars per million tokens, when the provider says (OpenRouter does). */
  pricing?: { inputPerMTok: number; outputPerMTok: number };
}

export type ModelProviderKind = "anthropic" | "openai" | "gemini" | "openrouter" | "groq" | "custom";

/** A model provider and whether the org has a key for it (Settings → Models & keys). The key itself never reaches the browser. */
export interface ModelProvider {
  /** The kind for built-in providers; "custom-<id>" for an OpenAI-compatible server. */
  id: ID;
  kind: ModelProviderKind;
  /** The provider's name, or what people called their custom server. */
  name: string;
  hint: string;
  connected: boolean;
  /** "org": the org's key, saved in Settings. "member": your own key (My keys). "env": a key set on the server, for everyone on it. */
  source?: "org" | "member" | "env";
  /** The key's last 4 characters. */
  keyHint?: string;
  /** How the key's last check went. */
  status?: "ok" | "invalid";
  lastVerifiedAt?: ISODate;
  baseUrl?: string;
}

/** A connected provider whose model list couldn't be fetched just now. */
export interface ModelListProblem {
  provider: string;
  message: string;
}

/**
 * Whose memory it is. "bot": learned in group chats, so the bot uses it in everyone's chats.
 * "you": learned in your DM with the bot, and used only there. Nobody sees another member's.
 */
export type MemoryScope = "bot" | "you";

/** Something a bot remembers (Settings → Memory, and the Memory tab in a bot's details). */
export interface MemoryItem {
  id: ID;
  botId: ID;
  text: string;
  scope: MemoryScope;
  createdAt?: ISODate;
  /** Set when someone corrected it after it was saved. */
  updatedAt?: ISODate;
}

/** Whether bots can remember on this server; when they can't, `reason` says what to set. */
export interface MemoryStatus {
  enabled: boolean;
  reason?: string;
}

/** Which provider's key the organization's memory uses: OpenAI or Google Gemini. */
export type MemoryKeyProvider = "openai" | "gemini";

/**
 * The organization's memory key (Settings → Memory): used only for remembering and recalling, never
 * for replies. Never the key itself, only its last 4 characters. No `provider`: there's none, so
 * memory uses the server's own key, if it has one.
 */
export interface MemoryKey {
  provider?: MemoryKeyProvider;
  keyHint?: string;
  /** When the key last passed its check. */
  checkedAt?: ISODate;
}

/** The organization's memory key as last loaded. */
export interface MemoryKeyLoad {
  status: "loading" | "ready" | "error";
  current?: MemoryKey;
}

/** One bot's memories as last loaded: all of them, or the matches for `query`. */
export interface MemoryList {
  status: "loading" | "ready" | "error";
  query: string;
  items: MemoryItem[];
  error?: string;
}

/* ---------- Files and storage (ADR 0017) ---------- */

/** Where the organization keeps bots' files: on the BotDesk server (Local), its own S3-compatible bucket, or Cloudinary. */
export type StorageProviderId = "local" | "s3" | "cloudinary";

/** An S3-compatible bucket as the API shows it: never the keys, only the access key's last 4 characters. */
export interface S3Storage {
  /** Empty for AWS itself. */
  endpoint: string;
  region: string;
  bucket: string;
  /** A folder inside the bucket; empty for its top. */
  prefix: string;
  accessKeyHint: string;
}

/** A Cloudinary product environment as the API shows it: the API key's last 4 characters, never the secret. */
export interface CloudinaryStorage {
  cloudName: string;
  apiKeyHint: string;
}

/** The organization's file storage (Settings → Computers). */
export interface FileStorage {
  provider: StorageProviderId;
  s3?: S3Storage;
  cloudinary?: CloudinaryStorage;
  /** Whether this server lets organizations keep files on its own disk (the operator can turn Local off). */
  localAvailable: boolean;
  /** When the S3 bucket last passed its check. */
  checkedAt?: ISODate;
}

/** The organization's storage as last loaded. */
export interface StorageLoad {
  status: "loading" | "ready" | "error";
  current?: FileStorage;
}

/** A file in a bot's folder (no `botId`: the shared folder every bot can read). */
export interface BotFile {
  id: ID;
  botId?: ID;
  /** Inside the folder: "reports/march.csv". */
  path: string;
  /** "botdesk/inbox-manager", or "botdesk/_shared". */
  folder: string;
  contentType: string;
  sizeBytes: number;
  /** False when it was saved to storage the organization no longer uses: listed, but it can't be opened. */
  available: boolean;
  createdAt: ISODate;
  updatedAt: ISODate;
  /** Where the browser opens it. Empty when there's nothing to open (a demo file in tests). */
  url: string;
}

/** One bot's files as last loaded. */
export interface BotFileList {
  status: "loading" | "ready" | "error";
  items: BotFile[];
  error?: string;
}

/** Where the organization's bots' browsers run: on the BotDesk server (Local) or at a cloud provider. */
export type BrowserProviderId = "local" | "steel" | "browserbase" | "kernel";

/** The organization's browser provider (Settings → Computers). The key never reaches the browser, only its last 4 characters. */
export interface BrowserProvider {
  provider: BrowserProviderId;
  keyHint?: string;
  /** Browserbase's project; empty for the key's own. */
  projectId: string;
  /** Whether this server lets bots use a browser on its own machine (the operator can turn Local off). */
  localAvailable: boolean;
  /** When a cloud provider's key last passed its check. */
  checkedAt?: ISODate;
}

/** The organization's browser provider as last loaded. */
export interface BrowserProviderLoad {
  status: "loading" | "ready" | "error";
  current?: BrowserProvider;
}

/** A bot's web browser (ADR 0017), as people see it: whether it can be watched here, and what's on it. */
export interface BotBrowser {
  /** False when this server can't show it (no browser, or the bots run in a separate worker), and in the demo. */
  available: boolean;
  open: boolean;
  url?: string;
  title?: string;
  /** The page's size in pixels (1280×800): clicks are sent in these. */
  width: number;
  height: number;
  /** A picture of the screen now (JPEG); add a changing query to get a fresh one. Empty when it isn't open. */
  screenUrl: string;
}

/** A bot's browser as last loaded. */
export interface BrowserLoad {
  status: "loading" | "ready" | "error";
  current?: BotBrowser;
  error?: string;
}

/** The keys a person may press in a bot's browser (the API's own list). */
export type BrowserKey =
  | "Enter" | "Tab" | "Shift+Tab" | "Backspace" | "Delete" | "Escape" | "Space"
  | "ArrowUp" | "ArrowDown" | "ArrowLeft" | "ArrowRight" | "Home" | "End" | "PageUp" | "PageDown";

/** One thing a person does in a bot's browser while taking over. Clicks are in page pixels. */
export type BrowserInput =
  | { kind: "click"; x: number; y: number }
  | { kind: "type"; text: string }
  | { kind: "key"; key: BrowserKey }
  | { kind: "scroll"; dy: number }
  | { kind: "open"; url: string };

/* ---------- Cloud computers (ADR 0020) ---------- */

/** Who rents the organization's cloud computers. Orgo only, for now. */
export type ComputerProviderId = "orgo";

/**
 * The organization's cloud computer provider (Settings → Computers), with its own key. Never the key,
 * only its last 4 characters. No `provider`: none yet, so bots can't have cloud computers.
 */
export interface ComputerProvider {
  provider?: ComputerProviderId;
  keyHint?: string;
  /** When the key last passed its check. */
  checkedAt?: ISODate;
  /** "key_refused": the provider stopped taking the key; it needs replacing. */
  status?: "ok" | "key_refused";
}

/** One command a bot ran (or asked to run) on its cloud computer: the Computer tab's terminal. */
export interface ComputerCommand {
  id: ID;
  /** computer.run, computer.inspect or computer.start_app. */
  tool: string;
  command: string;
  cwd?: string;
  /** "waiting_approval", "running", "succeeded", "failed", "denied"… */
  status: string;
  exitCode?: number;
  output?: string;
  seconds?: number;
  error?: string;
  at: ISODate;
}

/** LangSmith tracing of the organization's bots' runs (ADR 0023). No `provider`: not set up. */
export interface Tracing {
  provider?: "langsmith";
  keyHint?: string;
  region: "us" | "eu";
  project: string;
  workspaceId?: string;
  enabled: boolean;
  hideContents: boolean;
  checkedAt?: ISODate;
  /** The project list in LangSmith's web app. */
  projectUrl?: string;
}

export interface TracingLoad {
  status: "loading" | "ready" | "error";
  current?: Tracing;
}

/** What Settings → Models & keys sends. An empty `apiKey` keeps the saved key (not when the region changes). */
export interface TracingInput {
  apiKey: string;
  region: "us" | "eu";
  project: string;
  workspaceId: string | null;
  enabled: boolean;
  hideContents: boolean;
}

/** While a bot is working (ADR 0022): "now", it reads your message at its next step; "queue", it answers after it finishes. */
export type Delivery = "now" | "queue";

/** Voice input (ADR 0021): whether the composer's microphone works, and with which provider and model. */
export interface VoiceStatus {
  available: boolean;
  provider?: string;
  model?: string;
  /** When it's off: how to turn it on. */
  message?: string;
}

export interface VoiceLoad {
  status: "loading" | "ready" | "error";
  current?: VoiceStatus;
}

export interface ComputerProviderLoad {
  status: "loading" | "ready" | "error";
  current?: ComputerProvider;
}

/** Where a bot's cloud computer is. "none": it has none yet (Start makes one). */
export type CloudComputerStatus = "none" | "creating" | "starting" | "running" | "stopping" | "stopped" | "error";

/** A long-running process on the computer (a dev server, a worker), with the port it listens on. */
export interface ComputerApp {
  name: string;
  port: number | null;
  status: string;
}

/** A URL for one of the computer's ports. `access` "link": anyone with it; otherwise only the Orgo workspace's members. */
export interface ComputerPreview {
  url: string;
  port: number;
  access: string;
}

/** A bot's cloud computer as people see it in its Computer tab. Missing fields: not known (yet). */
export interface CloudComputer {
  status: CloudComputerStatus;
  name?: string;
  cpu?: number;
  /** In GB. */
  ram?: number;
  region?: string;
  startedAt?: ISODate;
  lastUsedAt?: ISODate;
  /** When BotDesk stops it if nothing uses it before then. */
  idleStopsAt?: ISODate;
  error?: string;
  /** The computer at Orgo, for people who also have the Orgo account. */
  orgoUrl?: string;
  apps: ComputerApp[];
  previews: ComputerPreview[];
}

export interface CloudComputerLoad {
  status: "loading" | "ready" | "error";
  current?: CloudComputer;
  error?: string;
}

/** The keys a person may press on a cloud computer (the API's own list; xdotool's names). */
export type ComputerKey =
  | "Enter" | "Tab" | "Escape" | "BackSpace" | "Delete" | "Up" | "Down" | "Left" | "Right"
  | "Home" | "End" | "Page_Up" | "Page_Down" | "ctrl+c" | "ctrl+v" | "ctrl+a" | "ctrl+l";

/** One thing a person does on a bot's cloud computer while taking over. Points are in the screen picture's own pixels. */
export type ComputerInput =
  | { kind: "click" | "double_click" | "right_click"; x: number; y: number }
  | { kind: "type"; text: string }
  | { kind: "key"; key: ComputerKey }
  | { kind: "scroll"; direction: "up" | "down"; x: number; y: number };

/** One UTC day of spend. Token counts come from the API; the demo has dollars only. */
export interface UsageDay {
  date: ISODate;
  tokensUsd: number;
  computerUsd: number;
  inputTokens?: number;
  outputTokens?: number;
  /** Tokens from models with no known price (custom servers, models missing from the price table). */
  unpricedTokens?: number;
}

/** Settings → Usage & budgets. Each bot's own spend is on the bot (`spentThisMonthUsd`). */
export interface UsageSummary {
  /** Oldest first, one per day. */
  days: UsageDay[];
  monthToDateUsd: number;
  /** Tokens this month whose price isn't known, so they aren't in the dollar totals. */
  unpricedTokens: number;
  /** What all the org's bots together may spend this month. Unset = no limit. */
  orgBudgetUsd?: number;
}

/**
 * A ready-made bot in the marketplace. On the API the catalogue comes from `GET /templates`
 * (`apps/api/src/templates/catalogue.json`); the demo shows the same templates.
 */
export interface Template {
  id: ID;
  name: string;
  role: string;
  category: string;
  description: string;
  /** What the hired bot is told to do. */
  instructions: string;
  avatarColor: BotAvatarColor;
  /** How careful the job needs it to be: a hired bot starts here or at the org's default, whichever is stricter. */
  securityLevel: SecurityLevel;
  /** The plugins it works in, by id ("gmail"); hiring switches them on in its Tools. On the API, only ones the server loaded. */
  plugins: ID[];
  /** DEMO: how many teams hired it. The API doesn't count, so it's left out there. */
  installs?: number;
}

export interface TemplateList {
  status: "loading" | "ready" | "error";
  items: Template[];
}

/**
 * A skill in the organization's Skills library (ADR 0025): know-how for one kind of task in the Agent
 * Skills format (a name, when to use it, instructions, and any reference files), kept once and given
 * to any bots that need it. Bots see its name and description, and read it when a task matches.
 */
export interface Skill {
  id: ID;
  /** Lowercase words with hyphens, like `launch-posts`. */
  name: string;
  /** When to use it: what a bot reads to choose it. */
  description: string;
  /** Written here, or imported from skills.sh. */
  source: "custom" | "skills.sh";
  /** From skills.sh: "owner/repo/skill". */
  sourceRef?: string;
  /** Its files, SKILL.md first. */
  files: SkillFile[];
  /** The bots it's switched on for. */
  botIds: ID[];
  updatedAt: string;
}

export interface SkillFile {
  path: string;
  sizeBytes: number;
}

/** A file of a skill besides SKILL.md, with its text: what a bot reads when the instructions point to it. */
export interface SkillFileText extends SkillFile {
  contents: string;
}

/** A skill with what it tells a bot to do (its SKILL.md without the frontmatter). */
export interface SkillDetail extends Skill {
  instructions: string;
  /** Every file besides SKILL.md, with its text. */
  otherFiles: SkillFileText[];
}

export interface SkillLibrary {
  status: "loading" | "ready" | "error";
  items: Skill[];
}

/** A new skill written here. */
export interface SkillInput {
  name: string;
  description: string;
  instructions: string;
}

/** A skill on skills.sh, as its search lists it. */
export interface FoundSkill {
  /** "owner/repo/skill": what to preview and import. */
  ref: string;
  name: string;
  /** "owner/repo". */
  source: string;
  installs: number;
}

/** A skills.sh skill before it's imported: every file, and the hash the import must match. */
export interface SkillPreview {
  ref: string;
  name: string;
  description: string;
  instructions: string;
  files: SkillFile[];
  /** Every file besides SKILL.md, with its text: all of it is read before importing. */
  otherFiles: SkillFileText[];
  hash: string;
  /** The library already has a skill by this name. */
  taken: boolean;
}

/** A bot's webhook (ADR 0027): a secret URL any app can post events to. Never its secret. */
export interface Webhook {
  id: ID;
  botId: ID;
  name: string;
  /** What the bot does with each event (an owner's or admin's words). */
  instructions: string;
  /** The URL's last 4 characters, to tell webhooks apart. */
  secretHint: string;
  enabled: boolean;
  received: number;
  lastReceivedAt?: ISODate;
  createdBy: ID;
  createdAt: ISODate;
}

export interface WebhookList {
  status: "loading" | "ready" | "error";
  items: Webhook[];
}

/* ---------- Local agents on the desktop (ADR 0033) ---------- */

/** The AI coding tools the desktop app can drive. */
export type LocalAgentId = "claude-code" | "codex" | "opencode" | "antigravity" | "copilot";

/** `ready`: installed, signed in, with models. `error`: installed but its check failed (`detail` says why). */
export type LocalAgentStatus = "ready" | "signed_out" | "not_installed" | "error";

/** One local agent on one desktop, as the desktop app last reported it. */
export interface LocalAgent {
  id: LocalAgentId;
  name: string;
  /** Null when it isn't installed. */
  version: string | null;
  status: LocalAgentStatus;
  /** "Signed in with your Claude plan", or why the check failed. */
  detail: string | null;
  /** What to run in a terminal to sign in ("codex login"), when it needs one. */
  signInCommand: string | null;
  /** An API key in the environment bills the person instead of their plan. */
  usesApiKey: boolean;
  /** Empty unless it's ready. */
  models: { id: string; name: string }[];
}

export type DesktopPlatform = "win32" | "darwin" | "linux";

/** A member's computer linked in the desktop app to run their local agents. Theirs only, in every org. */
export interface Desktop {
  id: ID;
  /** "Ali's PC": the computer's name, which people can change. */
  name: string;
  platform: DesktopPlatform;
  appVersion: string;
  /** The app called in during the last 90 seconds. */
  online: boolean;
  /** Missing until the app first calls in. */
  lastSeenAt?: ISODate;
  createdAt: ISODate;
  /** The link's last 4 characters, to tell links apart. */
  tokenHint: string;
  agents: LocalAgent[];
}

export interface DesktopList {
  status: "loading" | "ready" | "error";
  items: Desktop[];
}

/** `queued` and `working` are open: the run waits for the desktop (`waiting_desktop`). The rest are final. */
export type LocalTurnState = "queued" | "working" | "succeeded" | "failed" | "cancelled" | "expired";

/** A run's turn on a member's desktop, as the chat shows it: "Working in Claude Code on Ali's PC · 1:12". */
export interface LocalTurn {
  id: ID;
  state: LocalTurnState;
  desktopId?: ID;
  desktopName: string;
  agent: string;
  agentName: string;
  model: string;
  /** The tool's last status ("Reading files…"). */
  detail?: string;
  /**
   * When the desktop took it, as the server says (or when this page saw it go from queued to
   * working): the chat's clock runs from here. Unknown means no clock, rather than a wrong one.
   */
  startedAt?: ISODate;
  /** While queued: since when it's been waiting for the desktop (the event, or the run's start). */
  waitingSince?: ISODate;
}

/**
 * What the desktop app says about local agents on this computer (its `localAgents` bridge). The link's
 * token never reaches the page.
 */
export interface LocalAgentsState {
  /** The computer's own name: what a new desktop is called. */
  computerName: string;
  platform: DesktopPlatform;
  appVersion: string;
  linked: boolean;
  desktopId: ID | null;
  connection: "off" | "connecting" | "online" | "offline" | "unlinked";
  /** Where the tools work: one subfolder per bot. */
  folder: string;
  /** True while the app checks which tools are installed and signed in. */
  detecting: boolean;
  agents: LocalAgent[];
  activeTurns: { id: ID; botName: string; agent: string; startedAt: ISODate }[];
  /** False: the operating system can't keep the link safe, so it lasts only until the app closes. */
  secureStorage: boolean;
}

/** Where the desktop app's own update is. `unsupported`: this copy can't update itself (a portable or dev build). */
export type AppUpdateStatus = "idle" | "checking" | "up-to-date" | "available" | "downloading" | "ready" | "error" | "unsupported";

/** The desktop app's update, from its `updates` bridge. */
export interface AppUpdate {
  currentVersion: string;
  status: AppUpdateStatus;
  /** The new version, once one is found. */
  version: string | null;
  releaseNotes: string | null;
  releaseUrl: string | null;
  /** 0–100 while it downloads. */
  percent: number | null;
  checkedAt: ISODate | null;
  error: string | null;
}

/* ---------- Slash commands ---------- */

/**
 * What typing `/` at the start of a message offers (GLOSSARY: Slash command). The API owns the
 * list. `app`: the app does it and nothing is sent (Help, Stop, Forget, Routine, Approvals);
 * `task`: sent as your message and the bot does it; `direct`: sent, and BotDesk does it with no bot
 * replying (New conversation). `argsHint`: an example of the words after the name, empty when none.
 */
export interface SlashCommand {
  name: string;
  title: string;
  description: string;
  kind: "app" | "task" | "direct";
  argsHint: string;
}
