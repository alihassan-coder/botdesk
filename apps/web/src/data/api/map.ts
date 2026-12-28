import { isWaitReason } from "@/lib/local-waits";
import type { AccountConnection, ActionKind, Approval, ApprovalRecord, ArgsSchema, AwayItem, AwayReport, Bot, BotBrowser, BotFile, BotLessons, BotTrust, BrowserProvider, CloudComputer, ComputerProvider, Desktop, FilePart, FileStorage, FollowUp, HandoffPart, Invitation, Lesson, LocalTurn, McpServer, OwnApi, Membership, MemoryItem, MemoryKey, MemoryStatus, Message, MessagePart, Model, ModelProvider, Offer, Org, Promotion, ReplyWait, Routine, Skill, SkillDetail, SkillPreview, Template, Thread, Undoable, UndoAnswer, UsageSummary, User, Webhook } from "../types";
import { toLocalAgent } from "@/lib/desktop";
import { describeCron } from "@/lib/schedule";
import type { TaskChange } from "@/lib/tasks";
import type { ApiActionKind, ApiApproval, ApiApprovalRecord, ApiAwayItem, ApiAwayReport, ApiBot, ApiBotInput, ApiBotLessons, ApiBotTrust, ApiBrowser, ApiBrowserProvider, ApiComputer, ApiComputerProvider, ApiConnection, ApiDesktop, ApiFile, ApiFollowUp, ApiInvitation, ApiLesson, ApiLocalTurn, ApiMcpServer, ApiOwnApi, ApiMemory, ApiMemoryKey, ApiMemoryStatus, ApiMessage, ApiModel, ApiModelProvider, ApiOffer, ApiOrg, ApiPromotion, ApiRole, ApiRoutine, ApiSkill, ApiSkillDetail, ApiSkillPreview, ApiStorage, ApiTask, ApiTemplate, ApiThread, ApiUndoable, ApiUndoAnswer, ApiUsage, ApiUser, ApiWaited, ApiWebhook } from "./types";

/**
 * Turns API answers into the web app's own types, so screens never see API shapes.
 * A person's role belongs to their membership in an org, so it's passed in.
 * The API has no presence yet, so everyone shows as online.
 */
/**
 * API times are UTC. On SQLite (local dev) they come back without the "Z", which the browser
 * would read as local time, so a chat started just now said "5h". Add the "Z" when it's missing.
 */
export function asUtc(iso: string): string {
  return /(Z|[+-]\d\d:?\d\d)$/.test(iso) ? iso : `${iso}Z`;
}

export function toUser({ id, name, email, handle }: ApiUser, role: ApiRole): User {
  return { id, name, email, handle, role, presence: "online" };
}

/**
 * An org from an older API may lack newer settings. No ceiling sent means no ceiling (the API is what
 * enforces it); no chat history settings mean their defaults (summaries on, messages kept forever).
 */
export function toOrg({ id, name, slug, defaultSecurityLevel, maxSecurityLevel = "autonomous", historySummaries = true, historyRetentionDays = null, defaultModelId = null, checkersAnswered = true }: ApiOrg): Org {
  return { id, name, slug, defaultSecurityLevel, maxSecurityLevel, historySummaries, historyRetentionDays, defaultModelId, checkersAnswered };
}

/** An org you belong to, with your role in it (the org switcher's list). */
export function toMembership(org: ApiOrg): Membership {
  return { ...toOrg(org), role: org.role };
}

/** Drops the one-time invite link, so it never sits in the store. */
export function toInvitation({ id, email, role, createdAt, expiresAt }: ApiInvitation): Invitation {
  return { id, email, role, createdAt: asUtc(createdAt), expiresAt: asUtc(expiresAt) };
}

/** Bots on the API don't have computers or connections yet. Spend comes from the usage report (toUsage). */
/** A marketplace template; an API from before first messages sends none. */
export function toTemplate({ id, name, role, category, description, instructions, avatarColor, securityLevel, plugins, firstMessage = "", needsLocalAgent = false }: ApiTemplate): Template {
  return { id, name, role, category, description, instructions, avatarColor, securityLevel, plugins, firstMessage, needsLocalAgent };
}

/** An older API sends no `computer`: its bots have Files and a browser. */
export function toBot({ createdAt, computer = "browser", ...bot }: ApiBot): Bot {
  return { ...bot, computer, createdAt: asUtc(createdAt), computerMode: "none", connectionIds: [], spentThisMonthUsd: 0 };
}

/** The fields of a bot the API stores, ready to send. Anything else (computer, status…) stays behind. */
export function toApiBot(bot: Partial<Bot>): Partial<ApiBotInput> {
  const fields: Partial<ApiBotInput> = {};
  for (const key of ["name", "role", "description", "instructions", "avatarColor", "modelId", "backupModelId", "securityLevel", "memoryEnabled", "checksEnabled", "carriesOn", "computer", "browserOnComputer", "maxSteps", "maxMinutes"] as const) {
    if (bot[key] !== undefined) Object.assign(fields, { [key]: bot[key] });
  }
  if (bot.monthlyBudgetUsd !== undefined) fields.monthlyBudgetUsd = Math.round(bot.monthlyBudgetUsd);
  return fields;
}

/** A chat. `unread` is yours; a live `thread_updated` has none, so it reads as 0 there (the store keeps its own). */
export function toThread({ id, kind, title, botId, leadBotId, createdBy, participants, lastMessageAt, lastMessagePreview, unread, beganIn }: ApiThread): Thread {
  return {
    id, kind, title, participants, lastMessagePreview, lastMessageAt: asUtc(lastMessageAt), unread: unread ?? 0,
    ...(botId ? { botId } : {}),
    ...(leadBotId ? { leadBotId } : {}),
    ...(createdBy ? { createdBy } : {}),
    ...(beganIn === "slack" ? { beganIn } : {}),
  };
}

/* The part types the web app can show. Bots may send others later; those are left out until it can. */
const KNOWN_PARTS = new Set<MessagePart["type"]>([
  "text", "reasoning", "work-log", "computer-task", "approval", "tool-call", "question", "routine-created", "follow-up", "lesson", "offer", "file", "handoff", "slash-command", "receipt", "helpers",
]);

export function toMessage({ id, threadId, author, parts, status, createdAt }: ApiMessage): Message {
  const wait = toReplyWait(parts);
  return {
    id, threadId, status, createdAt: asUtc(createdAt),
    author: author.type === "system" || !author.id ? { type: "system", id: "system" } : { type: author.type, id: author.id },
    parts: parts.filter((part) => KNOWN_PARTS.has(part.type as MessagePart["type"])).map(toPart),
    ...limitStop(parts),
    ...(wait ? { waited: wait } : {}),
  };
}

/** What a saved reply waited for (ADR 0040), from its own part; a reason this version doesn't know is left out. */
function toReplyWait(parts: Record<string, unknown>[]): ReplyWait | undefined {
  const waited = parts.find((part) => part.type === "waited") as ApiWaited | undefined;
  const waits = (waited?.waits ?? []).flatMap(({ reason, agent, agentName, desktopName }): ReplyWait["waits"] =>
    // The computer was removed from the account since: it has no name any more.
    reason === "limit" || reason === "offline" || reason === "lost" ? [{ reason, agent, agentName, desktopName: desktopName ?? "the computer" }] : [],
  );
  if (!waited || waits.length === 0) return undefined;
  return {
    waits,
    ...(typeof waited.seconds === "number" ? { ms: waited.seconds * 1000 } : {}),
    ...(waited.requesterId ? { requesterId: waited.requesterId } : {}),
  };
}

/** A reply its run wrote when it reached its limit says so in a part of its own: Continue goes on from there. */
function limitStop(parts: Record<string, unknown>[]): Pick<Message, "error" | "errorCode" | "stoppedRunId" | "requesterId" | "cantContinue"> {
  const stop = parts.find((part) => part.type === "limit-stop");
  if (!stop) return {};
  const whose = typeof stop.requesterId === "string" ? { requesterId: stop.requesterId } : {};
  const not = typeof stop.cantContinue === "string" ? { cantContinue: stop.cantContinue } : {};
  return { error: String(stop.text), errorCode: "limit", stoppedRunId: String(stop.runId), ...whose, ...not };
}

/**
 * Parts are served as stored. A handoff card's nulls ("no result yet") and a file's null `botId`
 * (the shared folder) become missing fields.
 */
export function toPart(part: Record<string, unknown>): MessagePart {
  if (part.type !== "handoff" && part.type !== "file") return part as unknown as MessagePart;
  return Object.fromEntries(Object.entries(part).filter(([, value]) => value !== null)) as unknown as HandoffPart | FilePart;
}

/** What a handoff card shows of a Task, from a `task_updated` event. */
export function toTaskChange(task: ApiTask): TaskChange {
  return {
    taskId: task.id, status: task.status,
    ...(task.resultMessageId ? { resultMessageId: task.resultMessageId } : {}),
    ...(task.resultPreview ? { resultPreview: task.resultPreview } : {}),
    ...(task.error ? { error: task.error } : {}),
    ...(task.errorCode ? { errorCode: task.errorCode } : {}),
  };
}

/** The decider comes with a name, so the card can say who even if they've left the org. */
export function toApproval(a: ApiApproval): Approval {
  return {
    id: a.id, botId: a.botId, threadId: a.threadId, runId: a.runId, tool: a.tool,
    riskClass: a.riskClass, title: a.title, summary: a.summary, reason: a.reason, tainted: a.tainted,
    preview: a.preview, args: a.args, finalArgs: a.finalArgs, argsSchema: a.argsSchema as ArgsSchema | null,
    status: a.status, requestedAt: asUtc(a.requestedAt), expiresAt: asUtc(a.expiresAt),
    ...(a.decidedAt ? { decidedAt: asUtc(a.decidedAt) } : {}),
    ...(a.decidedBy ? { decidedBy: a.decidedBy.id, decidedByName: a.decidedBy.name } : {}),
    ...(a.alwaysAllow
      ? { alwaysAllow: { stillAsksWhenTainted: a.alwaysAllow.stillAsksWhenTainted, ...(a.alwaysAllow.commandPrefix ? { commandPrefix: a.alwaysAllow.commandPrefix } : {}), ...(a.alwaysAllow.exact ? { exact: true } : {}), ...(a.alwaysAllow.site ? { site: a.alwaysAllow.site } : {}), ...(a.alwaysAllow.sends ? { sends: a.alwaysAllow.sends } : {}) } }
      : {}),
    ...(a.desktop ? { desktop: { id: a.desktop.id, name: a.desktop.name, agent: a.desktop.agent, agentName: a.desktop.agentName } } : {}),
    ...(a.filled?.length ? { filled: a.filled } : {}),
    ...(a.sends?.length ? { sends: a.sends.map(({ fields, unread, raw, ...request }) => ({ ...request, fields: fields.map(({ covered, ...field }) => (covered ? { ...field, covered } : field)), ...(unread ? { unread } : {}), ...(typeof raw === "string" ? { raw } : {}) })) } : {}),
    ...(a.pageWords?.length ? { pageWords: a.pageWords } : {}),
    ...(a.refusedBefore ? { refusedBefore: a.refusedBefore } : {}),
    ...(a.hasPicture ? { hasPicture: true } : {}),
    ...(a.note ? { note: a.note } : {}),
    ...(a.record ? { record: toApprovalRecord(a.record) } : {}),
    ...(a.promotion ? { promotion: toPromotion(a.promotion) } : {}),
    ...(a.secondOpinion ? { secondOpinion: a.secondOpinion } : {}),
  };
}

function toApprovalRecord({ last, ...record }: ApiApprovalRecord): ApprovalRecord {
  return {
    ...record,
    ...(last && last.status !== "pending" && last.status !== "expired"
      ? { last: { status: last.status, ...(last.note ? { note: last.note } : {}), ...(last.decidedBy ? { by: last.decidedBy } : {}) } }
      : {}),
  };
}

export function toPromotion(p: ApiPromotion): Promotion {
  return {
    id: p.id, botId: p.botId, status: p.status, title: p.title, approvals: p.approvals, approvedByYou: p.approvedByYou,
    asksAgainAfter: p.asksAgainAfter, stillAsksWhenTainted: p.stillAsksWhenTainted, canAnswer: p.canAnswer,
    ...(p.commandPrefix ? { commandPrefix: p.commandPrefix } : {}),
    ...(p.accountLabel ? { accountLabel: p.accountLabel } : {}),
    ...(p.reason ? { reason: p.reason } : {}),
    ...(p.detail ? { detail: p.detail } : {}),
    ...(p.settledBy ? { settledBy: p.settledBy } : {}),
    ...(p.settledAt ? { settledAt: asUtc(p.settledAt) } : {}),
  };
}

function toActionKind(k: ApiActionKind): ActionKind {
  return {
    key: k.key, state: k.state, title: k.title, canRemove: k.canRemove, stillAsksWhenTainted: k.stillAsksWhenTainted,
    approvedInARow: k.approvedInARow, approvalsNeeded: k.approvalsNeeded, days: k.days, daysNeeded: k.daysNeeded,
    ...(k.commandPrefix ? { commandPrefix: k.commandPrefix } : {}),
    ...(k.exact ? { exact: true } : {}),
    ...(k.accountLabel ? { accountLabel: k.accountLabel } : {}),
    ...(k.since ? { since: asUtc(k.since) } : {}),
    ...(k.ruleId ? { ruleId: k.ruleId } : {}),
    ...(k.savedBy ? { savedBy: k.savedBy } : {}),
    ...(k.why ? { why: k.why } : {}),
    ...(k.promotion ? { promotion: toPromotion(k.promotion) } : {}),
  };
}

/** A bot's record as an employee (ADR 0041); the API's nulls are left out. */
export function toBotTrust(t: ApiBotTrust): BotTrust {
  return {
    level: t.level, limits: t.limits, counts: t.counts, kinds: t.kinds.map(toActionKind),
    ...(t.question ? { question: toPromotion(t.question) } : {}),
    latest: t.latest.flatMap(({ status, note, decidedBy, decidedAt, ...decision }) =>
      status === "pending"
        ? []
        : [{ ...decision, status, ...(note ? { note } : {}), ...(decidedBy ? { by: decidedBy } : {}), ...(decidedAt ? { decidedAt: asUtc(decidedAt) } : {}) }],
    ),
  };
}

/* ---------- Usage and budgets ---------- */

/** The usage report as the web app keeps it: the summary, plus each bot's spend by bot id. A budget of null is no limit. */
export function toUsage(usage: ApiUsage): { summary: UsageSummary; spentByBot: Record<string, number> } {
  return {
    summary: {
      days: usage.days.map((d) => ({
        date: d.date, tokensUsd: d.modelsUsd, computerUsd: d.computersUsd,
        inputTokens: d.inputTokens, outputTokens: d.outputTokens, unpricedTokens: d.unpricedTokens,
      })),
      monthToDateUsd: usage.monthToDateUsd,
      unpricedTokens: usage.unpricedTokens,
      ...(usage.orgBudgetUsd ? { orgBudgetUsd: usage.orgBudgetUsd } : {}),
    },
    spentByBot: Object.fromEntries(usage.bots.map((b) => [b.botId, b.spentUsd])),
  };
}

/* ---------- Models & keys ---------- */

/** The API sends null for "not known"; the web app leaves those fields out. */
export function toModelProvider({ source, keyHint, status, lastVerifiedAt, baseUrl, keysPage, ...provider }: ApiModelProvider): ModelProvider {
  return {
    ...provider,
    ...(source ? { source } : {}),
    ...(keyHint ? { keyHint } : {}),
    ...(status ? { status } : {}),
    ...(lastVerifiedAt ? { lastVerifiedAt: asUtc(lastVerifiedAt) } : {}),
    ...(baseUrl ? { baseUrl } : {}),
    ...(keysPage ? { keysPage } : {}),
  };
}

export function toModel({ id, provider, name, contextWindow, pricing, vision }: ApiModel): Model {
  return {
    id, provider, name,
    ...(contextWindow ? { contextWindow } : {}),
    ...(pricing ? { pricing: { inputPerMTok: pricing.inputPerMtok, outputPerMTok: pricing.outputPerMtok } } : {}),
    ...(typeof vision === "boolean" ? { vision } : {}),
  };
}

/* ---------- Files and storage ---------- */

export function toFileStorage({ provider, s3, cloudinary, builtIn, localAvailable, checkedAt }: ApiStorage): FileStorage {
  return {
    provider, localAvailable,
    ...(s3 ? { s3 } : {}), ...(cloudinary ? { cloudinary } : {}), ...(builtIn ? { builtIn } : {}), ...(checkedAt ? { checkedAt: asUtc(checkedAt) } : {}),
  };
}

/** `url` is where its bytes are (`fileApi.contentUrl`), passed in so this stays free of addresses. */
export function toBotFile({ botId, createdAt, updatedAt, ...file }: ApiFile, url: string): BotFile {
  return { ...file, ...(botId ? { botId } : {}), createdAt: asUtc(createdAt), updatedAt: asUtc(updatedAt), url };
}

export function toBrowserProvider({ provider, keyHint, projectId, localAvailable, checkedAt }: ApiBrowserProvider): BrowserProvider {
  return { provider, projectId, localAvailable, ...(keyHint ? { keyHint } : {}), ...(checkedAt ? { checkedAt: asUtc(checkedAt) } : {}) };
}

/** `screenUrl` is where its picture is (`browserApi.screenUrl`); it's left empty while the browser is closed. */
export function toBotBrowser({ available, open, url, title, width, height }: ApiBrowser, screenUrl: string): BotBrowser {
  return {
    available, open, width, height, screenUrl: available && open ? screenUrl : "",
    ...(url ? { url } : {}), ...(title ? { title } : {}),
  };
}

/* ---------- Cloud computers (ADR 0020) ---------- */

export function toComputerProvider({ provider, keyHint, checkedAt, status }: ApiComputerProvider): ComputerProvider {
  if (!provider) return {};
  return { provider, ...(keyHint ? { keyHint } : {}), ...(checkedAt ? { checkedAt: asUtc(checkedAt) } : {}), ...(status ? { status } : {}) };
}

/** Nulls ("not known") become missing fields; the Orgo computer's own id stays on the API. */
export function toCloudComputer(c: ApiComputer): CloudComputer {
  const known = <T,>(value: T | null | undefined) => value ?? undefined;
  const time = (iso: string | null | undefined) => (iso ? asUtc(iso) : undefined);
  const computer: CloudComputer = {
    status: c.status, apps: c.apps ?? [], previews: c.previews ?? [],
    name: known(c.name), cpu: known(c.cpu), ram: known(c.ram), region: known(c.region), error: known(c.error), orgoUrl: known(c.orgoUrl),
    startedAt: time(c.startedAt), lastUsedAt: time(c.lastUsedAt), idleStopsAt: time(c.idleStopsAt),
  };
  return Object.fromEntries(Object.entries(computer).filter(([, value]) => value !== undefined)) as unknown as CloudComputer;
}

/* ---------- Memory ---------- */

/** The API doesn't say which bot a memory belongs to (it's in the URL), so it's passed in. */
export function toMemory({ id, text, scope, createdAt, updatedAt }: ApiMemory, botId: string): MemoryItem {
  return {
    id, botId, text, scope,
    ...(createdAt ? { createdAt: asUtc(createdAt) } : {}),
    ...(updatedAt && updatedAt !== createdAt ? { updatedAt: asUtc(updatedAt) } : {}),
  };
}

export function toMemoryStatus({ enabled, reason }: ApiMemoryStatus): MemoryStatus {
  return { enabled, ...(reason ? { reason } : {}) };
}

export function toMemoryKey({ provider, keyHint, checkedAt }: ApiMemoryKey): MemoryKey {
  if (!provider) return {};
  return { provider, ...(keyHint ? { keyHint } : {}), ...(checkedAt ? { checkedAt: asUtc(checkedAt) } : {}) };
}

/** A connection without the fields screens don't use; times read as UTC. */
export function toAccountConnection(c: ApiConnection): AccountConnection {
  const { id, connectorId, ownerKind, ownerUserId, ownerBotId, authType, accountLabel, scopes, status, statusReason } = c;
  return {
    id, connectorId, ownerKind, ownerUserId, ownerBotId, authType, accountLabel, scopes, status, statusReason,
    createdAt: asUtc(c.createdAt), lastUsedAt: c.lastUsedAt ? asUtc(c.lastUsedAt) : null,
  };
}

export function toMcpServer(s: ApiMcpServer): McpServer {
  const { id, pluginId, name, url, authKind, authHeader, status, statusReason, toolsHash, toolsChanged } = s;
  return {
    id, pluginId, name, url, authKind, authHeader, status, statusReason, toolsHash, toolsChanged, ownAppOnly: s.ownAppOnly ?? false,
    tools: s.tools.map(({ name, serverName, title, description, annotations, inputSchema, outputSchema, state, enabled, risk, previous }) => ({
      name, serverName, title, description, annotations, inputSchema, outputSchema: outputSchema ?? null, state, enabled, risk,
      previous: previous ? { ...previous, outputSchema: previous.outputSchema ?? null } : null,
    })),
    lastCheckedAt: s.lastCheckedAt ? asUtc(s.lastCheckedAt) : null,
    iconUrl: s.iconUrl ?? null, // older APIs don't send it
  };
}

export function toOwnApi(a: ApiOwnApi): OwnApi {
  const { id, pluginId, name, address, about, keyKind, keyName, docsUrl, docsKind, docsProblem, operationCount, operationsLeftOut } = a;
  return { id, pluginId, name, address, about, keyKind, keyName, docsUrl, docsKind, docsProblem, operationCount, operationsLeftOut };
}

/* ---------- Routines ---------- */

const OUTCOMES: Partial<Record<NonNullable<ApiRoutine["lastResult"]>, NonNullable<Routine["lastOutcome"]>>> = {
  succeeded: "success",
  failed: "failed",
  cancelled: "failed",
  waiting_approval: "needs-approval",
  needs_attention: "needs-approval",
  waiting_desktop: "running",
  queued: "running",
  running: "running",
  skipped: "skipped",
};

/** The API's instructions become the routine's description; its cron line becomes words. */
export function toRoutine(r: ApiRoutine): Routine {
  const outcome = r.lastResult ? OUTCOMES[r.lastResult] : undefined;
  return {
    id: r.id, botId: r.botId ?? "", name: r.name, description: r.instructions ?? "", schedule: describeCron(r.cron),
    source: "edit", steps: [], enabled: r.enabled, cron: r.cron, timezone: r.timezone,
    ...(r.lastRunAt ? { lastRunAt: asUtc(r.lastRunAt) } : {}),
    ...(outcome ? { lastOutcome: outcome } : {}),
    ...(r.nextRunAt ? { nextRunAt: asUtc(r.nextRunAt) } : {}),
    ...(r.createdBy ? { createdBy: r.createdBy } : {}),
    ...(r.disabledReason ? { disabledReason: r.disabledReason } : {}),
    ...(r.instructions === null ? { instructionsHidden: true } : {}),
  };
}

export function toFollowUp({ id, botId, threadId, requesterId, title, instructions, dueAt, status, reason, until, quietTimes, cameBackAt, createdAt }: ApiFollowUp): FollowUp {
  return {
    id, botId, threadId, requesterId, title, instructions, status, quietTimes, dueAt: asUtc(dueAt), createdAt: asUtc(createdAt),
    ...(reason ? { reason } : {}),
    ...(until ? { until: asUtc(until) } : {}),
    ...(cameBackAt ? { cameBackAt: asUtc(cameBackAt) } : {}),
  };
}

/** A lesson as you may see it (ADR 0062). */
export function toLesson({ id, botId, status, text, signal, about, forEveryone, taughtBy, createdAt, answeredAt, changedBy, changedAt, didntStick, replaces, canAnswer, canChange, canTeachEveryone }: ApiLesson): Lesson {
  return {
    id, botId, status, text, signal, about, forEveryone, didntStick, replaces, canAnswer, canChange, canTeachEveryone, createdAt: asUtc(createdAt),
    ...(taughtBy ? { taughtBy } : {}),
    ...(answeredAt ? { answeredAt: asUtc(answeredAt) } : {}),
    ...(changedBy ? { changedBy } : {}),
    ...(changedAt ? { changedAt: asUtc(changedAt) } : {}),
  };
}

export function toBotLessons({ kept, gone, room, before, now }: ApiBotLessons): BotLessons {
  return {
    kept: kept.map(toLesson), gone: gone.map(toLesson), room,
    ...(before ? { before: { actions: before.actions, corrected: before.corrected } } : {}),
    ...(now ? { now: { actions: now.actions, corrected: now.corrected } } : {}),
  };
}

/** A bot's offer to do by itself what you keep asking for (ADR 0065). */
export function toOffer({ id, botId, status, name, words, askedAt, cron, timezone, routineId, securityLevel, withoutAsking, teammates, otherTeammates, computerAgent, createdAt, answeredAt }: ApiOffer): Offer {
  return {
    id, botId, status, name, words, cron, timezone, securityLevel, withoutAsking, teammates, otherTeammates, askedAt: askedAt.map(asUtc), createdAt: asUtc(createdAt),
    ...(routineId ? { routineId } : {}),
    ...(computerAgent ? { computerAgent } : {}),
    ...(answeredAt ? { answeredAt: asUtc(answeredAt) } : {}),
  };
}

/** A skill in the library (ADR 0025). */
export function toSkill({ id, name, description, source, sourceRef, files, botIds, updatedAt }: ApiSkill): Skill {
  return { id, name, description, source, ...(sourceRef ? { sourceRef } : {}), files, botIds, updatedAt: asUtc(updatedAt) };
}

export function toSkillDetail(skill: ApiSkillDetail): SkillDetail {
  return { ...toSkill(skill), instructions: skill.instructions, otherFiles: skill.otherFiles };
}

export function toSkillPreview({ ref, name, description, instructions, files, otherFiles, hash, taken }: ApiSkillPreview): SkillPreview {
  return { ref, name, description, instructions, files, otherFiles, hash, taken };
}

/** A webhook, without the URL (shown once, by the action that made it). */
export function toWebhook({ id, botId, name, instructions, secretHint, enabled, received, lastReceivedAt, createdBy, createdAt }: ApiWebhook): Webhook {
  return {
    id, botId, name, instructions, secretHint, enabled, received, createdBy, createdAt: asUtc(createdAt),
    ...(lastReceivedAt ? { lastReceivedAt: asUtc(lastReceivedAt) } : {}),
  };
}

/* ---------- Local agents (ADR 0033) ---------- */

/** One of your desktops. Its agents are read like the desktop app's own report (lib/desktop.ts). */
export function toDesktop(d: ApiDesktop): Desktop {
  return {
    id: d.id, name: d.name, platform: d.platform, appVersion: d.appVersion, online: d.online, createdAt: asUtc(d.createdAt), tokenHint: d.tokenHint,
    alwaysOn: d.alwaysOn ?? false,
    ...(d.runsBrowser === undefined ? {} : { runsBrowser: d.runsBrowser }),
    ...(d.lastSeenAt ? { lastSeenAt: asUtc(d.lastSeenAt) } : {}),
    agents: d.agents.map(toLocalAgent).filter((a) => a !== null),
  };
}

/**
 * A local turn from `local_turn_updated`. The contract sends no start time, so the chat's clock
 * starts at the event that said the desktop took it (`at`), kept from `before` after that; a
 * `startedAt` from the API wins. A wait's start works the same way. `at` is undefined when nothing
 * says when the turn came to be as it is (a chat opened in the middle of it).
 */
export function toLocalTurn(t: ApiLocalTurn, before: LocalTurn | undefined, at: string | undefined): LocalTurn {
  // Handed to another agent ("Use another model"), it starts over: only the plan's progress is still true.
  const same = before?.id === t.id && before.agent === t.agent ? before : undefined;
  // The server's start time; else the moment this page saw the turn go from queued to working.
  // Joined mid-turn without one (a reload, a status update): no clock rather than a wrong one.
  const startedAt = t.startedAt ? asUtc(t.startedAt) : (same?.startedAt ?? (t.state === "working" && same?.state === "queued" && at ? asUtc(at) : undefined));
  const plan = toTurnPlan(t.plan) ?? (before?.id === t.id ? before.plan : undefined);
  const turn: LocalTurn = {
    id: t.id, state: t.state, desktopName: t.desktopName, agent: t.agent, agentName: t.agentName, model: t.model,
    ...(t.desktopId ? { desktopId: t.desktopId } : {}),
    ...(t.detail ? { detail: t.detail } : (same?.detail ? { detail: same.detail } : {})),
    ...(startedAt ? { startedAt } : {}),
    ...(isWaitReason(t.waitingReason) ? { waitingReason: t.waitingReason } : {}),
    ...(t.state === "waiting_limit" && t.resumeAt ? { resumeAt: asUtc(t.resumeAt) } : {}),
    ...(t.limitsUsed ? { limitsUsed: t.limitsUsed } : {}),
    ...(plan ? { plan } : {}),
    ...(t.requesterId ? { requesterId: t.requesterId } : {}),
  };
  const waitingSince = t.state === "working" ? undefined : t.waitingSince ? asUtc(t.waitingSince) : sinceOf(turn, same, at);
  return waitingSince ? { ...turn, waitingSince } : turn;
}

/** Since when a turn waits: kept while it stays in the same state (in the queue, then away, is one wait), else `at`. */
function sinceOf(turn: LocalTurn, before: LocalTurn | undefined, at: string | undefined): string | undefined {
  if (before?.state === turn.state) return before.waitingSince;
  return at ? asUtc(at) : undefined;
}

/** The agent's checklist: a step with no words is left out, and one is done when either word for it says so. */
function toTurnPlan(plan: ApiLocalTurn["plan"]): LocalTurn["plan"] {
  if (!Array.isArray(plan)) return undefined;
  return plan.flatMap(({ step, text, status }) => {
    const words = step ?? text;
    return words ? [{ step: words, done: status === "done" || status === "completed" }] : [];
  });
}

/* ---------- Undo ---------- */

const toUndoable = ({ undo, undone }: ApiUndoable): Undoable => ({ ...(undo ? { undo } : {}), ...(undone ? { undone: { ...undone, at: asUtc(undone.at) } } : {}) });

export const toUndoAnswer = ({ results, by, at }: ApiUndoAnswer): UndoAnswer => ({ results, by, at: at && asUtc(at) });

/* ---------- While you were away ---------- */

function toAwayItem(item: ApiAwayItem): AwayItem {
  return {
    id: item.id, outcome: item.outcome, source: item.source, title: item.title, helperBotIds: item.helperBotIds,
    at: asUtc(item.at), times: item.times, problems: item.problems,
    actions: item.actions.map(({ text, count, looked, savedFiles, undo, undone }) => ({ text, count, looked, savedFiles, ...toUndoable({ undo, undone }) })),
    files: item.files.map((f) => ({ id: f.id, path: f.path, ...(f.botId ? { botId: f.botId } : {}) })),
    tasks: item.tasks.map(({ id, botName, task, status }) => ({ id, botName, task, status })),
    ...(item.botId ? { botId: item.botId } : {}),
    ...(item.threadId ? { threadId: item.threadId } : {}),
    ...(item.reason ? { reason: item.reason } : {}),
    ...(item.repeat ? { repeat: item.repeat } : {}),
  };
}

/** The away report; its approvals go into the store by themselves, so here are only their ids. */
export function toAwayReport(report: ApiAwayReport): AwayReport {
  return {
    since: asUtc(report.since), until: asUtc(report.until), firstVisit: report.firstVisit, more: report.more,
    counts: { done: report.counts.done, answered: report.counts.answered, failed: report.counts.failed },
    done: report.done.map(toAwayItem), failed: report.failed.map(toAwayItem),
    approvalIds: report.approvals.map((a) => a.id),
    checks: report.checks,
    nextUp: report.nextUp.map((next) => ({ ...next, at: asUtc(next.at) })),
  };
}
