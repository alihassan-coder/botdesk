/** Shapes the API sends back (JSON is camelCase). See http://localhost:8000/api/docs. */

import type { Helper } from "../types";

export type ApiRole = "owner" | "admin" | "member";

export interface ApiUser {
  id: string;
  name: string;
  email: string;
  handle: string;
  /** Your time zone as your browser last said it (null: not yet). Missing for other members and on an older API. */
  timezone?: string | null;
}

/** An organization, with the signed-in user's role in it. */
export interface ApiOrg {
  id: string;
  name: string;
  slug: string;
  role: ApiRole;
  /** null = no limit. */
  monthlyBudgetUsd?: number | null;
  defaultSecurityLevel: ApiSecurityLevel;
  /** The ceiling: no bot here acts above it ("full-access" = none; organizations start at "autonomous"). */
  maxSecurityLevel: ApiSecurityLevel;
  /** Chat history (ADR 0019). Left out by an older API: summaries on, messages kept forever. */
  historySummaries?: boolean;
  /** null = keep messages forever. */
  historyRetentionDays?: ApiRetentionDays | null;
  /** null (or left out by an older API) = BotDesk picks. */
  defaultModelId?: string | null;
  /** Left out by an older API, which can't be answered either. */
  checkersAnswered?: boolean;
}

/** `GET /orgs/{id}/checkers` (ADR 0041): who could check bots' work, and who may. */
export interface ApiCheckers {
  answered: boolean;
  checkers: { reader: string; name: string | null; model: string | null; company: string; allowed: boolean; onMembersKeys?: boolean }[];
}

export type ApiRetentionDays = 30 | 90 | 180 | 365;

/** Who is signed in, and which organizations they belong to. */
export interface ApiMe {
  user: ApiUser;
  organizations: ApiOrg[];
  /** The server's worker is only there for work (ADR 0061). Left out by an older API. */
  workerSleeps?: boolean;
}

export interface ApiMember extends ApiUser {
  role: ApiRole;
}

export interface ApiInvitation {
  id: string;
  email: string;
  role: "admin" | "member";
  createdAt: string;
  expiresAt: string;
}

/** Only the answer to creating an invite has the link; it's shown once. */
export interface ApiNewInvitation extends ApiInvitation {
  inviteUrl: string;
}

export type ApiSecurityLevel = "read-only" | "ask-before-acting" | "autonomous" | "full-access";

/** A marketplace template (`GET /templates`). */
/** `GET /orgs/{id}/slash-commands`: what typing `/` offers (services/slash_command_service.py). */
export interface ApiSlashCommand {
  name: string;
  title: string;
  description: string;
  kind: "app" | "task" | "direct";
  argsHint: string;
}

export interface ApiTemplate {
  id: string;
  name: string;
  role: string;
  category: string;
  description: string;
  instructions: string;
  avatarColor: ApiBot["avatarColor"];
  securityLevel: ApiSecurityLevel;
  /** The apps it works in, by plugin id. */
  plugins: string[];
  /** An older API sends neither of these. */
  firstMessage?: string;
  needsLocalAgent?: boolean;
}

export interface ApiBot {
  id: string;
  name: string;
  handle: string;
  role: string;
  description: string;
  instructions: string;
  avatarColor: "indigo" | "violet" | "sky" | "emerald" | "amber" | "rose" | "orange" | "slate";
  /** "provider:model", or "" for the organization's default model. */
  modelId: string;
  /** Answers when the model's provider can't; "" for none. Left out by an older API. */
  backupModelId?: string;
  /** Its own limits per task; null: the server's. Sending 0 clears one. Left out by an older API. */
  maxSteps?: number | null;
  maxMinutes?: number | null;
  securityLevel: ApiSecurityLevel;
  monthlyBudgetUsd: number;
  memoryEnabled: boolean;
  checksEnabled?: boolean;
  /** ADR 0054. Left out by an older API: on. */
  carriesOn?: boolean;
  /** ADR 0020. Left out by an older API: "browser". */
  computer?: "browser" | "cloud";
  /** ADR 0058. Null: this server offers it to no bot. Left out by an older API. */
  browserOnComputer?: boolean | null;
  createdBy?: string | null;
  status: "idle" | "working" | "waiting-approval" | "sleeping" | "error";
  createdAt: string;
}

/** What you send to hire or edit a bot; the API fills in id, handle, status and createdAt. */
export type ApiBotInput = Pick<
  ApiBot,
  "name" | "role" | "description" | "instructions" | "avatarColor" | "modelId" | "backupModelId" | "securityLevel" | "monthlyBudgetUsd" | "memoryEnabled" | "checksEnabled" | "carriesOn" | "computer" | "browserOnComputer" | "maxSteps" | "maxMinutes"
>;

/* ---------- Usage and budgets ---------- */

export interface ApiUsageDay {
  date: string;
  modelsUsd: number;
  computersUsd: number;
  inputTokens: number;
  outputTokens: number;
  unpricedTokens: number;
}

/** A bot's spend this calendar month (UTC). `budgetUsd` null = no limit. */
export interface ApiBotSpend {
  botId: string;
  name: string;
  spentUsd: number;
  budgetUsd: number | null;
  inputTokens: number;
  outputTokens: number;
  unpricedTokens: number;
}

export interface ApiUsage {
  days: ApiUsageDay[];
  monthStart: string;
  monthToDateUsd: number;
  orgBudgetUsd: number | null;
  unpricedTokens: number;
  bots: ApiBotSpend[];
  pricesChecked: string;
}

/* ---------- Models & keys ---------- */

export interface ApiModelProvider {
  id: string;
  kind: "anthropic" | "openai" | "gemini" | "openrouter" | "groq" | "custom";
  name: string;
  hint: string;
  connected: boolean;
  /** "member": your own key (My keys), only ever in your own list. */
  source: "org" | "member" | "env" | null;
  keyHint: string | null;
  status: "ok" | "invalid" | null;
  lastVerifiedAt: string | null;
  baseUrl: string | null;
  /** "platform.openai.com/api-keys"; null for custom servers. Left out by an older API. */
  keysPage?: string | null;
  /** Left out by an older API. */
  searchesWeb?: boolean;
}

/**
 * Add or replace a key. Custom servers also send a base URL and a name; their key may be "".
 * Editing a custom server: "" keeps the saved key while the base URL is unchanged; a new base URL
 * needs the key again, or `noKey: true` to drop it.
 */
export interface ApiProviderKeyInput {
  apiKey: string;
  baseUrl?: string;
  label?: string;
  noKey?: boolean;
}

export interface ApiProviderTest {
  ok: boolean;
  error: string | null;
  provider: ApiModelProvider;
}

export interface ApiModel {
  id: string;
  provider: string;
  name: string;
  contextWindow: number | null;
  pricing: { inputPerMtok: number; outputPerMtok: number } | null;
  /** null = nobody says. Left out by an older API. */
  vision?: boolean | null;
}

export interface ApiModelList {
  models: ApiModel[];
  errors: { provider: string; message: string }[];
  /** What a bot without a model of its own uses today, for you; null = nothing to use yet. */
  default?: { id: string; name: string; source: "organization" | "picked" | "your_plan" } | null;
}

/* ---------- Chats ---------- */

export interface ApiThread {
  id: string;
  kind: "dm" | "group";
  title: string;
  /** For DMs, the bot the chat is with. */
  botId: string | null;
  /** Groups: the bot that answers a message that mentions no bot. Always null for a DM. */
  leadBotId: string | null;
  /** Who started the chat (null if their account is gone). */
  createdBy: string | null;
  participants: { type: "user" | "bot"; id: string }[];
  lastMessageAt: string;
  /** "" until the chat has a message. */
  lastMessagePreview: string;
  /** Messages after you last read the chat that someone else wrote. Left out of `thread_updated`. */
  unread?: number;
  /** The messaging app it began in: "slack". Missing from an older API. */
  beganIn?: string | null;
}

export interface ApiMessage {
  id: string;
  threadId: string;
  /** `id` is null for system messages. */
  author: { type: "user" | "bot" | "system"; id: string | null };
  /** Message parts as stored; only some types are known to the web app. */
  parts: Record<string, unknown>[];
  status: "streaming" | "complete" | "error";
  createdAt: string;
}

/** The `waited` part of a reply (ADR 0040): what its local turn waited for, each once, and how long in all. */
export interface ApiWaited {
  type: "waited";
  waits: { reason: string; agent: string; agentName: string; desktopName: string | null }[];
  seconds: number | null;
  requesterId?: string | null;
}

/** The message you sent, plus one run per bot that will reply. */
export interface ApiSentMessage extends ApiMessage {
  runIds: string[];
}

/* ---------- Runs ---------- */

export type ApiRunStatus =
  | "queued" | "running" | "waiting_approval" | "needs_attention" | "waiting_handoff" | "waiting_desktop" | "succeeded" | "failed" | "cancelled";

/** A handed-off Task (TaskOut, ADR 0014): the `task_updated` event's `data.task`. */
export interface ApiTask {
  id: string;
  threadId: string;
  parentRunId: string;
  childRunId: string | null;
  /** The message holding the Task's handoff card. */
  messageId: string | null;
  fromBotId: string | null;
  /** Null once the bot is removed (the Task stays). */
  toBotId: string | null;
  task: string;
  status: "queued" | "working" | "done" | "failed" | "cancelled";
  resultMessageId: string | null;
  resultPreview: string | null;
  error: string | null;
  errorCode: "budget" | "timeout" | "stopped" | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  deadlineAt: string;
}

/** One piece of work by one bot, from a message to its reply. */
export interface ApiRun {
  id: string;
  botId: string;
  threadId: string;
  triggerMessageId: string | null;
  replyMessageId: string | null;
  /** The person it works for: only they may continue it or try it again. */
  requesterId?: string | null;
  status: ApiRunStatus;
  stepsUsed: number;
  maxSteps: number;
  maxSeconds: number;
  /** Which round of its limits it is in, going on by itself (ADR 0054). Left out by an older API: the first. */
  round?: number;
  rounds?: number;
  /** Why it failed, or why it needs attention. */
  error: string | null;
  /** Why it failed, as `run_failed`'s `code`. */
  errorCode?: string | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  /** A `waiting_desktop` run's turn, if the API sends it with the run (not in the contract yet; read when present). */
  localTurn?: ApiLocalTurn | null;
}

/** A chat's runs, and its newest event id: follow the stream after it and nothing is missed. */
export interface ApiThreadRuns {
  runs: ApiRun[];
  /** Its newest runs that failed or were stopped before they answered. An API from before Try again sends none. */
  unanswered?: ApiRun[];
  /** The chat's newest event when the runs were read. */
  lastEventId: number;
  /** Just before the unfinished runs' first events: following from here replays them. */
  replayFrom: number;
}

/* ---------- Approvals ---------- */

export type ApiRiskClass = "read" | "write-internal" | "write-external" | "external-send" | "spend" | "destructive" | "credential";
export type ApiApprovalStatus = "pending" | "approved" | "edited" | "denied" | "expired";

/** A tool call paused until a person decides. Same shape in the list, `decide` and the events. */
export interface ApiApproval {
  id: string;
  runId: string;
  threadId: string;
  botId: string;
  toolExecutionId: string;
  /** Plugin id + tool name, like "demo.send_email". */
  tool: string;
  title: string;
  summary: string;
  riskClass: ApiRiskClass;
  reason: string;
  tainted: boolean;
  args: Record<string, unknown>;
  finalArgs: Record<string, unknown> | null;
  /** JSON Schema of the tool's arguments; null if the tool is gone. */
  argsSchema: Record<string, unknown> | null;
  preview: { label: string; value: string }[];
  /** In the bot's browser (ADR 0064): what it fills in, what the page wants to send, the page's own words. Older APIs leave them out. */
  filled?: { label: string; value: string }[];
  sends?: { method: string; address: string; fields: { label: string; value: string; covered: "private" | "typed" | null }[]; unread: string; raw?: string | null }[];
  pageWords?: { label: string; value: string }[];
  refusedBefore?: "this" | "site" | null;
  hasPicture?: boolean;
  status: ApiApprovalStatus;
  requestedAt: string;
  expiresAt: string;
  decidedAt: string | null;
  decidedBy: { id: string; name: string } | null;
  /** What "Always allow" would save (ADR 0026); null when no rule may cover this call. Older APIs leave it out. */
  alwaysAllow?: { commandPrefix: string | null; stillAsksWhenTainted: boolean; exact?: boolean; site?: string | null; sends?: string | null } | null;
  /** A local agent's question (ADR 0033): set when the approval belongs to a local turn. Older APIs leave it out. */
  desktop?: { id: string; name: string; agent: string; agentName: string } | null;
  /** What the person who denied it said was wrong. */
  note?: string | null;
  /** Yours to see (ADR 0041), so events, which everyone in the chat gets, leave these two out. */
  record?: ApiApprovalRecord | null;
  promotion?: ApiPromotion | null;
  /** Only when another AI finds the action doesn't fit the request (ADR 0041). Older APIs leave it out. */
  secondOpinion?: { sentence: string; checker: string } | null;
}

type ApiPerson = { id: string; name: string };

export interface ApiApprovalRecord {
  approvedInARow: number;
  approvedByYou: boolean;
  last: { status: ApiApprovalStatus; note: string | null; decidedBy: ApiPerson | null; decidedAt: string } | null;
}

/** A bot asking to do one kind of action by itself, or losing that. */
export interface ApiPromotion {
  id: string;
  botId: string;
  status: "offered" | "accepted" | "not-yet" | "never" | "withdrawn" | "lost" | "setback";
  tool: string;
  title: string;
  commandPrefix: string | null;
  accountLabel: string | null;
  approvals: number;
  approvedByYou: boolean;
  asksAgainAfter: number;
  stillAsksWhenTainted: boolean;
  reason: "denied" | "edited" | "undone" | "found-wrong" | "asked" | null;
  detail: string | null;
  settledBy: ApiPerson | null;
  settledAt: string | null;
  createdAt: string;
  canAnswer: boolean;
}

export type ApiAlwaysAsks = "spend" | "destructive" | "credential" | "acts-for-you" | "websites" | "own-api" | "outside" | "not-earned" | "never";

export interface ApiActionKind {
  key: string;
  state: "by-itself" | "asks-again" | "on-its-way" | "always-asks";
  tool: string;
  title: string;
  commandPrefix: string | null;
  exact?: boolean;
  accountLabel: string | null;
  since: string | null;
  ruleId: string | null;
  savedBy: ApiPerson | null;
  canRemove: boolean;
  stillAsksWhenTainted: boolean;
  approvedInARow: number;
  approvalsNeeded: number;
  days: number;
  daysNeeded: number;
  why: ApiAlwaysAsks | null;
  counts: ApiDecisionCounts;
  promotion: ApiPromotion | null;
}

type ApiDecisionCounts = { approved: number; edited: number; denied: number; expired: number };

/** A bot's record as an employee (`GET /orgs/{id}/bots/{botId}/trust`, ADR 0041). */
export interface ApiBotTrust {
  level: ApiBot["securityLevel"];
  question: ApiPromotion | null;
  kinds: ApiActionKind[];
  limits: ApiAlwaysAsks[];
  counts: ApiDecisionCounts;
  latest: {
    approvalId: string; threadId: string; title: string; summary: string; status: ApiApprovalStatus;
    note: string | null; decidedBy: ApiPerson | null; decidedAt: string | null;
  }[];
}

export type ApiDecision = {
  decision: "approve" | "deny";
  editedArgs?: Record<string, unknown>;
  /** Approve and always allow: for a command tool, the words its commands start with. */
  remember?: { commandPrefix?: string };
  /** With a denial: what was wrong. */
  note?: string;
};

/**
 * One live update from `GET /threads/{id}/events` (the SSE `data:` line).
 * The SSE `event:` name is the same as `kind`, and the SSE `id:` the same as `id`.
 */
export type ApiRunEvent = {
  id: number;
  runId: string | null;
  threadId: string;
  createdAt: string;
} & (
  | { kind: "message_saved"; data: { message: ApiMessage } }
  | { kind: "run_started"; data: { botId: string; requesterId?: string } }
  | { kind: "message_delta"; data: { messageId: string; botId: string; text: string } }
  /** The answer is written and being checked (ADR 0041); "fixing": the bot writes it again, and its next words replace it. */
  | { kind: "reply_check"; data: { messageId: string; botId: string; state: "checking" | "fixing" } }
  /** `code` "limit": the run used its steps or its time and answered with what it had (its reply holds a `limit-stop` part). */
  | { kind: "run_finished"; data: { status: "succeeded" | "cancelled"; code?: "limit" } }
  /** `code`: why, when the web offers a way on (see `ReplyErrorCode`). */
  | { kind: "run_failed"; data: { status: "failed"; error: string; code?: string } }
  | { kind: "tool_started"; data: { toolExecutionId: string; tool: string; risk: ApiRiskClass; args: Record<string, unknown> } }
  | {
      kind: "tool_finished";
      data: { toolExecutionId: string; tool: string; status: "succeeded" | "failed" | "denied" | "unknown"; result: unknown; error: string | null };
    }
  | { kind: "approval_requested"; data: { approval: ApiApproval } }
  /** A second opinion came in and something looks wrong: the same approval, with its `secondOpinion`. */
  | { kind: "approval_opinion"; data: { approval: ApiApproval } }
  | { kind: "approval_decided"; data: { approval: ApiApproval } }
  /** `after` is missing on older events: read it as "approval". "attention": a person said whether a half-run call was done. */
  | { kind: "run_resumed"; data: { botId: string; after?: "approval" | "tasks" | "attention" | "limit" } }
  /** At its limit with its plan unfinished, it goes on by itself: "round 2 of 4" (ADR 0054). */
  | { kind: "run_round"; data: { round: number; of: number } }
  /** A bot showed or updated its plan: the reply's checklist card (`part` is a work-log part). */
  | { kind: "plan_updated"; data: { messageId: string | null; botId: string; part: Record<string, unknown> } }
  /** What the bot's helpers are doing (ADR 0047): the ones that changed. The first event has all of them. */
  | { kind: "helpers_updated"; data: { messageId: string; botId: string; id: string; helpers: Helper[] } }
  | { kind: "run_needs_attention"; data: { status: "needs_attention"; error: string } }
  /** Sent on the parent run: a Task was created, started or ended. */
  | { kind: "task_updated"; data: { task: ApiTask } }
  /** The parent run paused until the Tasks it handed off have ended. */
  | { kind: "run_waiting_handoff"; data: { status: "waiting_handoff"; taskIds: string[] } }
  /** A group was renamed, or people or bots were added or removed (no unread count: the stream is shared). */
  | { kind: "thread_updated"; data: { thread: ApiThread } }
  /** A message sent with "send now" was taken by the run that was working (ADR 0022). */
  | { kind: "message_read"; data: { messageId: string } }
  /** A local turn was made, taken by the desktop, got a status, or ended (ADR 0033). */
  | { kind: "local_turn_updated"; data: { runId: string; botId: string; turn: ApiLocalTurn } }
  /** What the bot does by itself changed, or it asks (ADR 0041). Only where to look: who sees a question depends on who asks. */
  | { kind: "trust_updated"; data: { botId: string; approvalId: string | null } }
  /** A follow-up was set, ran, was cancelled or missed (ADR 0054). */
  | { kind: "follow_up_updated"; data: { followUp: ApiFollowUp } }
  /** A lesson was answered, reworded, removed or put back (ADR 0062). Only where to look: what you may see of it is yours. */
  | { kind: "lesson_updated"; data: { lessonId: string; botId: string } }
  /** An offer was answered (ADR 0065), here or on another device. Only its person sees it. */
  | { kind: "offer_updated"; data: { offerId: string; botId: string } }
  /** The bot checked something and found nothing new: `messageId`, the line that said it came back, is gone. */
  | { kind: "run_quiet"; data: { messageId: string | null } }
);

/**
 * Every kind above, once each. The browser hears only the kinds it listens for, and says nothing about the
 * others: so one that's missing here doesn't compile.
 */
const EVERY_KIND: Record<ApiRunEvent["kind"], true> = {
  message_saved: true, run_started: true, message_delta: true, reply_check: true, run_finished: true, run_failed: true,
  tool_started: true, tool_finished: true, approval_requested: true, approval_opinion: true, approval_decided: true,
  run_resumed: true, run_needs_attention: true, task_updated: true, run_waiting_handoff: true, thread_updated: true,
  message_read: true, plan_updated: true, helpers_updated: true, local_turn_updated: true, trust_updated: true,
  follow_up_updated: true, lesson_updated: true, offer_updated: true, run_quiet: true, run_round: true,
};
export const RUN_EVENT_KINDS = Object.keys(EVERY_KIND) as ApiRunEvent["kind"][];

/* ---------- Files and storage (ADR 0017) ---------- */

export interface ApiS3Storage {
  endpoint: string;
  region: string;
  bucket: string;
  prefix: string;
  accessKeyHint: string;
}

/** GET/PUT /orgs/{id}/storage. */
export interface ApiStorage {
  provider: "local" | "database" | "s3" | "cloudinary";
  s3: ApiS3Storage | null;
  /** An API from before the built-in storage sends none. */
  builtIn?: { usedBytes: number; quotaBytes: number; fileMaxBytes: number; serverFull?: boolean } | null;
  /** An API from before Cloudinary sends none. */
  cloudinary?: { cloudName: string; apiKeyHint: string } | null;
  localAvailable: boolean;
  checkedAt: string | null;
}

/** What PUT /storage takes. `secretAccessKey` left out keeps the saved one (storage that is already S3). */
export type ApiStorageInput =
  | { provider: "local" }
  | { provider: "database" }
  | { provider: "s3"; s3: { endpoint?: string; region: string; bucket: string; prefix?: string; accessKeyId: string; secretAccessKey?: string } }
  | { provider: "cloudinary"; cloudinary: { cloudName: string; apiKey: string; apiSecret?: string } };

export interface ApiFile {
  id: string;
  botId: string | null;
  path: string;
  folder: string;
  contentType: string;
  sizeBytes: number;
  available: boolean;
  createdAt: string;
  updatedAt: string;
}

/** GET/PUT /orgs/{id}/browser-provider. */
export interface ApiBrowserProvider {
  provider: "local" | "steel" | "browserbase" | "kernel";
  keyHint: string | null;
  projectId: string;
  localAvailable: boolean;
  checkedAt: string | null;
}

/** What PUT /browser-provider takes. `apiKey` left out keeps the saved one (the same provider). `projectId`: Browserbase only. */
export type ApiBrowserProviderInput =
  | { provider: "local" }
  | { provider: "steel" | "browserbase" | "kernel"; apiKey?: string; projectId?: string };

/** GET /orgs/{id}/bots/{botId}/browser, and what POST …/browser/input answers. */
export interface ApiBrowser {
  available: boolean;
  open: boolean;
  url: string | null;
  title: string | null;
  width: number;
  height: number;
}

/* ---------- Cloud computers (ADR 0020) ---------- */

/** GET /orgs/{id}/bots/{botId}/computer/activity: the bot's recent commands, oldest first (from your chats). */
export interface ApiComputerActivity {
  items: {
    id: string;
    tool: string;
    command: string;
    cwd: string | null;
    status: string;
    exitCode: number | null;
    output: string | null;
    seconds: number | null;
    error: string | null;
    at: string;
  }[];
}

/** GET/PUT /orgs/{id}/tracing (ADR 0023). provider null: not set up. Never the key. */
export interface ApiTracing {
  provider: "langsmith" | null;
  keyHint: string | null;
  region: "us" | "eu";
  project: string;
  workspaceId: string | null;
  enabled: boolean;
  hideContents: boolean;
  checkedAt: string | null;
  projectUrl: string | null;
}

/** GET /orgs/{id}/voice (ADR 0021): whether voice input works for you, and with which provider and model. */
export interface ApiVoice {
  available: boolean;
  provider: string | null;
  model: string | null;
  message: string | null;
}

/** POST /orgs/{id}/voice/transcriptions. */
export interface ApiTranscription {
  text: string;
  provider: string;
  model: string;
}

/** GET/PUT /orgs/{id}/computer-provider. provider null: none yet. */
export interface ApiComputerProvider {
  provider: "orgo" | null;
  keyHint: string | null;
  checkedAt: string | null;
  status: "ok" | "key_refused" | null;
}

/** GET /orgs/{id}/bots/{botId}/computer, and what start and stop answer. */
export interface ApiComputer {
  status: "none" | "creating" | "starting" | "running" | "stopping" | "stopped" | "error";
  name: string | null;
  remoteId: string | null;
  cpu: number | null;
  ram: number | null;
  region: string | null;
  startedAt: string | null;
  lastUsedAt: string | null;
  idleStopsAt: string | null;
  error: string | null;
  orgoUrl: string | null;
  apps: { name: string; port: number | null; status: string }[];
  previews: { url: string; port: number; access: string }[];
}

/* ---------- Memory ---------- */

export interface ApiMemory {
  id: string;
  text: string;
  createdAt: string | null;
  updatedAt: string | null;
  /** "bot": learned in group chats; "you": learned in your own DM with the bot. */
  scope: "bot" | "you";
}

export interface ApiMemoryStatus {
  enabled: boolean;
  reason: string | null;
}

/** GET/PUT /orgs/{id}/memory-key. provider null: none, so memory uses the server's key, if any. */
export interface ApiMemoryKey {
  provider: "openai" | "gemini" | null;
  keyHint: string | null;
  checkedAt: string | null;
}

/* ---------- Plugins ---------- */

/** A plugin the server loaded and its tools (GET /orgs/{id}/plugins). */
export interface ApiPlugin {
  id: string;
  name: string;
  version: string;
  description: string;
  tools: { name: string; title: string; description: string; risk: ApiRiskClass }[];
}

/* ---------- Connections (ADR 0010) ---------- */

type ApiTool = { name: string; title: string; description: string; risk: ApiRiskClass };

/** A plugin as Connect apps lists it (GET /orgs/{id}/connectors). */
/** An MCP server (GET /orgs/{id}/mcp-servers). Never carries its header key. */
export interface ApiMcpServer {
  id: string;
  pluginId: string;
  name: string;
  url: string;
  authKind: "none" | "header" | "oauth";
  authHeader: string | null;
  status: "active" | "unreachable" | "needs_sign_in" | "needs_reconnect";
  statusReason: string | null;
  tools: {
    name: string; serverName: string; title: string | null; description: string | null; annotations: Record<string, unknown>;
    inputSchema: Record<string, unknown>; outputSchema?: Record<string, unknown> | null; state: "approved" | "changed" | "pending" | "removed"; enabled: boolean;
    risk: "read" | "write-internal" | "write-external" | "external-send" | "destructive";
    previous: { title: string | null; description: string | null; inputSchema: Record<string, unknown> | null; outputSchema?: Record<string, unknown> | null } | null;
  }[];
  toolsHash: string;
  /** Older APIs don't send it. */
  ownAppOnly?: boolean;
  toolsChanged: number;
  lastCheckedAt: string | null;
  createdAt: string;
  createdBy: string | null;
  /** A data:image URI read from the server's handshake. Older APIs don't send it. */
  iconUrl?: string | null;
}

/** POST /orgs/{id}/mcp-servers: a server that wants a sign-in comes back with where to go. */
export type ApiMcpServerAdded = ApiMcpServer & { authorizeUrl: string | null };

export interface ApiMcpServerInput {
  name: string; url: string; apiKeyHeader?: string; apiKeyValue?: string; signIn?: boolean; oauthClientId?: string; oauthClientSecret?: string;
}

export interface ApiMcpToolChoice {
  serverName: string;
  enabled: boolean;
  risk: ApiMcpServer["tools"][number]["risk"];
}

/** An app connected by its API (GET /orgs/{id}/own-apis). Never carries its key. */
export interface ApiOwnApi {
  id: string;
  pluginId: string;
  name: string;
  address: string;
  about: string;
  keyKind: "none" | "bearer" | "header" | "query" | "basic";
  keyName: string | null;
  docsUrl: string | null;
  docsKind: "none" | "description" | "page";
  docsProblem: string | null;
  docsReadAt: string | null;
  operationCount: number;
  operationsLeftOut: number;
  createdAt: string;
  createdBy: string | null;
}

export interface ApiOwnApiInput {
  name: string; address: string; about: string; keyKind: ApiOwnApi["keyKind"]; keyName?: string; key?: string; docsUrl?: string;
}

/** POST /orgs/{id}/own-apis/test */
export interface ApiOwnApiTest { outcome: "answered" | "key_refused" | "error" | "no_answer"; status: number | null; message: string }

export interface ApiConnector {
  id: string;
  name: string;
  description: string;
  version: string;
  authType: "oauth2" | "api_key" | null;
  setup: "ready" | "not-configured";
  accessLevels: string[];
  defaultAccess: string | null;
  tools: ApiTool[];
}

/** One authorised account (GET /orgs/{id}/connections). Never carries its credential. */
export interface ApiConnection {
  id: string;
  connectorId: string;
  ownerKind: "member" | "bot" | "org";
  ownerUserId: string | null;
  ownerBotId: string | null;
  authType: "oauth2" | "api_key";
  accountLabel: string;
  scopes: string[];
  status: "active" | "needs_reconnect" | "revoked";
  statusReason: string | null;
  createdAt: string;
  lastUsedAt: string | null;
  createdBy: string | null;
}

export interface ApiConnectionOwner {
  ownerKind: "member" | "bot" | "org";
  botId?: string;
}

/** A bot's tools (GET/PUT /orgs/{id}/bots/{bot}/tools). */
export interface ApiBotTools {
  plugins: {
    pluginId: string;
    name: string;
    description: string;
    authType: "oauth2" | "api_key" | null;
    enabled: boolean;
    connectionId: string | null;
    tools: ApiTool[];
    triggers?: { name: string; title: string; description: string; enabled: boolean; subscriberId: string | null; problem: string | null }[];
    /** MCP servers only (slice 7.4). */
    mcp?: { toolsWaiting: number; problem: string | null; orgAccount: boolean } | null;
    /** About how many tokens its tools add to every model call. */
    promptTokens?: number;
    /** Its tools come only when the bot looks them up (on-demand tools, ADR 0024). */
    onDemand?: boolean;
  }[];
}

/* ---------- Routines ---------- */

/** A routine on the API: `instructions` say what to do; `cron` (5 fields) runs in `timezone` (IANA, its creator's). */
export interface ApiRoutine {
  id: string;
  botId: string | null;
  createdBy: string | null;
  name: string;
  /** Null for members who didn't create it: only its creator, owners and admins read it. */
  instructions: string | null;
  cron: string;
  timezone: string;
  enabled: boolean;
  securityLevel: ApiSecurityLevel | null;
  disabledReason: string | null;
  lastRunAt: string | null;
  nextRunAt: string | null;
  /** The latest run's status, or "skipped" (its previous run was still going, or a budget ran out). */
  lastResult: ApiRunStatus | "skipped" | null;
  createdAt: string;
}

/** GET /orgs/{id}/follow-ups (ADR 0054). */
export interface ApiFollowUp {
  id: string;
  botId: string;
  threadId: string;
  requesterId: string;
  title: string;
  instructions: string;
  dueAt: string;
  status: "waiting" | "came_back" | "cancelled" | "missed";
  reason: string | null;
  until: string | null;
  quietTimes: number;
  cameBackAt: string | null;
  createdAt: string;
}

/** GET /orgs/{id}/lessons?threadId= (ADR 0062). */
export interface ApiLesson {
  id: string;
  botId: string;
  status: "suggested" | "kept" | "declined" | "replaced" | "removed";
  text: string;
  signal: "told" | "denied" | "edited" | "undone";
  about: string;
  forEveryone: boolean;
  taughtBy: string | null;
  threadId: string | null;
  createdAt: string;
  answeredAt: string | null;
  changedBy: string | null;
  changedAt: string | null;
  didntStick: boolean;
  replaces: Record<"everyone" | "own", { id: string; text: string; forEveryone: boolean }[]>;
  canAnswer: boolean;
  canChange: boolean;
  canTeachEveryone: boolean;
}

/** GET /orgs/{id}/offers?threadId= (ADR 0065): yours in this chat, the newest first. */
export interface ApiOffer {
  id: string;
  botId: string;
  status: "open" | "accepted" | "declined";
  name: string;
  words: string;
  askedAt: string[];
  cron: string;
  timezone: string;
  routineId: string | null;
  securityLevel: ApiSecurityLevel;
  withoutAsking: string[];
  teammates: { name: string; withoutAsking: string[] }[];
  otherTeammates: boolean;
  computerAgent: string | null;
  createdAt: string;
  answeredAt: string | null;
}

interface ApiLessonPeriod {
  since: string;
  until: string;
  actions: number;
  corrected: number;
}

/** GET /orgs/{id}/bots/{bot}/lessons */
export interface ApiBotLessons {
  kept: ApiLesson[];
  gone: ApiLesson[];
  room: Record<"everyone" | "own", { lessons: number; mostLessons: number; characters: number; mostCharacters: number }>;
  before: ApiLessonPeriod | null;
  now: ApiLessonPeriod | null;
}

export interface ApiRoutineInput {
  botId: string;
  name: string;
  instructions: string;
  cron: string;
  timezone: string;
  enabled: boolean;
}

/** Skills (ADR 0025). */
export interface ApiSkill {
  id: string;
  name: string;
  description: string;
  source: "custom" | "skills.sh";
  sourceRef: string | null;
  files: { path: string; sizeBytes: number }[];
  botIds: string[];
  createdAt: string;
  updatedAt: string;
}

export interface ApiSkillDetail extends ApiSkill {
  instructions: string;
  otherFiles: { path: string; sizeBytes: number; contents: string }[];
}

export interface ApiFoundSkill {
  ref: string;
  name: string;
  source: string;
  installs: number;
}

export interface ApiSkillPreview {
  ref: string;
  name: string;
  description: string;
  instructions: string;
  files: { path: string; sizeBytes: number }[];
  otherFiles: { path: string; sizeBytes: number; contents: string }[];
  hash: string;
  taken: boolean;
}

/** Webhook triggers (ADR 0027). `url` only when it was just made (or renewed). */
export interface ApiWebhook {
  id: string;
  botId: string;
  name: string;
  instructions: string;
  secretHint: string;
  enabled: boolean;
  received: number;
  lastReceivedAt: string | null;
  createdBy: string;
  createdAt: string;
  url?: string;
}

/* ---------- Local agents on the desktop (ADR 0033) ---------- */

/** One local agent on a desktop, as the desktop app reported it (LocalAgentOut). */
export interface ApiLocalAgent {
  id: string;
  name: string;
  version: string | null;
  status: "ready" | "signed_out" | "not_installed" | "error";
  detail: string | null;
  signInCommand: string | null;
  usesApiKey: boolean;
  models: { id: string; name: string }[];
}

/** One of your desktops (DesktopOut): `GET /desktops`, `PATCH /desktops/{id}`. */
export interface ApiDesktop {
  id: string;
  name: string;
  platform: "win32" | "darwin" | "linux";
  appVersion: string;
  online: boolean;
  lastSeenAt: string | null;
  createdAt: string;
  tokenHint: string;
  /** Linked with the `botdesk` command (ADR 0052). An API from before it doesn't say. */
  alwaysOn?: boolean;
  /** Its version is new enough for a bot's browser there (ADR 0064). An API from before it doesn't say. */
  runsBrowser?: boolean;
  agents: ApiLocalAgent[];
}

/** `POST /desktops/link-code`: a code that links one always-on computer, in this answer only. */
export interface ApiLinkCode {
  code: string;
  expiresAt: string;
}

/** `POST /desktops`: the desktop, and its token, which is in this answer only. */
export interface ApiNewDesktop {
  desktop: ApiDesktop;
  token: string;
}

/** A local turn as `local_turn_updated` describes it. `startedAt` isn't in the contract: read when present. */
export interface ApiLocalTurn {
  id: string;
  /** `waiting_limit`, `interrupted` and `parked` are open too: the turn waits, then carries on (ADR 0040). */
  state: "queued" | "working" | "waiting_limit" | "interrupted" | "parked" | "succeeded" | "failed" | "cancelled" | "expired";
  desktopId: string | null;
  desktopName: string;
  agent: string;
  agentName: string;
  model: string;
  detail: string | null;
  startedAt?: string | null;
  /* Waiting and resuming (ADR 0040, local agents tools contract). Older APIs send none of these. */
  waitingReason?: string | null;
  /** The limit's reset time plus one minute; null when nobody said when it resets. */
  resumeAt?: string | null;
  /** How many of its plan's limits the turn has met so far. */
  limitsUsed?: number;
  /** The agent's checklist (ADR 0036). */
  plan?: { step?: string; text?: string; status?: string }[] | null;
  /** Since when it waits, and whose plan and computer it uses. */
  waitingSince?: string | null;
  requesterId?: string | null;
}

/* ---------- While you were away ---------- */

/** What can still be undone of a receipt's row or an away action, and what was (ADR 0051). Left out by an API from before. */
export interface ApiUndoable {
  undo?: { actionIds: string[]; removes?: string[] } | null;
  undone?: { count: number; by: { id: string | null; name: string }; at: string; detail: string | null } | null;
}

/** `POST /orgs/{id}/actions/undo`. */
export interface ApiUndoAnswer {
  results: { actionId: string; state: "undone" | "kept" | "failed"; detail: string | null }[];
  /** Null, like `at`, when every one failed. */
  by: { id: string | null; name: string } | null;
  at: string | null;
}

export interface ApiAwayItem {
  id: string;
  outcome: "done" | "answered" | "failed" | "skipped";
  source: "you" | "routine" | "trigger" | "bot" | "follow-up";
  title: string;
  botId: string | null;
  helperBotIds: string[];
  threadId: string | null;
  at: string;
  actions: ({ text: string; count: number; looked: boolean; savedFiles: boolean } & ApiUndoable)[];
  files: { id: string; botId: string | null; path: string }[];
  tasks: { id: string; botId: string | null; botName: string; task: string; status: "queued" | "working" | "done" | "failed" | "cancelled" }[];
  /** What didn't happen: "1 email wasn't sent". */
  problems: string[];
  reason: string | null;
  times: number;
  repeat: { botId: string; name: string; instructions: string } | null;
}

/** `GET /orgs/{id}/away`: what your bots did since you were last here, from their records. */
export interface ApiAwayReport {
  since: string;
  /** Sent back with `POST …/away/seen`: anything after it is in the next report. */
  until: string;
  firstVisit: boolean;
  more: boolean;
  counts: { done: number; answered: number; needsYou: number; failed: number };
  done: ApiAwayItem[];
  failed: ApiAwayItem[];
  approvals: ApiApproval[];
  checks: { runId: string; botId: string; threadId: string; reason: string }[];
  nextUp: { routineId: string; botId: string; name: string; at: string; timezone: string }[];
  dailyEmail: ApiDailyEmail;
}

export interface ApiDailyEmail {
  available: boolean;
  /** Minute of the day in UTC; null while it's off. */
  minute: number | null;
  /** You opened the link we sent to your address; until then nothing goes out. */
  confirmed: boolean;
}
