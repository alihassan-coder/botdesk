"use client";

/**
 * Client-side data store for the UI.
 *
 * Two modes, picked by NEXT_PUBLIC_API_URL:
 * - Set: apps/api (see `./api`) holds accounts (sign-in, profile, password), your
 *   organizations, their members, invitations and bots, and your chats: the chat list,
 *   each bot's DM, message history, sending, and bot replies streamed live over the
 *   chat's event stream (with a Stop button), and approvals: cards in the chat, live from
 *   the stream, and the Approvals page from the list; and Models & keys: providers, their
 *   keys, your own keys (My keys) and live model lists; the org's security ceiling; new
 *   organizations; the org's chat history settings; what each bot remembers (Memory), loaded per bot,
 *   and the org's memory key; and Usage &
 *   budgets: daily spend, each bot's spend this month and the org's budget; and Routines:
 *   listed with the org, created, edited, switched on and off, run now and removed; and
 *   bots' Files: where the org keeps them (Settings → Computers) and each bot's list; and
 *   each bot's Browser: watching it and taking over. Recent chats' messages are also kept on
 *   this device (./message-cache.ts), so a chat opens at once after a reload. Apps
 *   aren't all on the API yet, so some stay mock.
 * - Not set (tests, e2e, demos): everything is the in-memory mock, with fake bot replies.
 * Guest mode ("Explore the demo") uses the mock in either case, so people can look
 * around without an account; it never calls the API.
 * Screens can't tell the difference: they use the hooks and actions below either way.
 */
import { useCallback, useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { fileNameOf, freePath, previewOf } from "@/lib/attachments";
import { makeHandle } from "@/lib/handle";
import { parseMentions } from "@/lib/mentions";
import { parseSlashCommand } from "@/lib/slash-commands";
import { HOP_LIMIT, chainStoppedText, routeMessage, type BotReply, type ChatBots } from "@/lib/mention-routing";
import { previewFromArgs } from "@/lib/args-form";
import { strictestLevel } from "@/lib/security-level";
import { accountFor, rememberOAuthReturn } from "@/lib/connections";
import { saveDraft } from "@/lib/drafts";
import { browser } from "@/lib/navigate";
import { appUpdates, desktopAppVersion, isDesktop, localAgents } from "@/lib/desktop";
import { linkCommand, PUBLIC_SERVER, reachableFrom } from "@/lib/always-on";
import { directChat } from "@/lib/direct-chat";
import { firstName } from "@/lib/home";
import { addressHere, askToNotify, deviceName, mayNotify, subscribeHere, unsubscribeHere } from "@/lib/push";
import { isLocalModel, LOCAL_PROVIDER, localAgentModels, localAgentName, parseLocalModel } from "@/lib/local-agents";
import { describeCron } from "@/lib/schedule";
import { notedWait, waitOf, waitedThing, type Requester } from "@/lib/local-waits";
import { afterUndo } from "@/lib/undo";
import { approvalApi, authApi, awayApi, botApi, browserApi, computerApi, connectionApi, desktopApi, fileApi, followUpApi, healthApi, inviteApi, lessonApi, mcpApi, memoryApi, modelApi, offerApi, orgApi, ownApiApi, pluginApi, pushApi, routineApi, runApi, skillApi, slackApi, slashCommandApi, templateApi, threadApi, tracingApi, undoApi, usageApi, voiceApi, webhookApi } from "./api/botdesk";
import { apiBaseUrl, ApiError, DATABASE_UNAVAILABLE, onDatabaseHeard } from "./api/client";
import { messageCache } from "./message-cache";
import { asUtc, toAccountConnection, toApiBot, toApproval, toAwayReport, toBot, toBotBrowser, toBotFile, toBotLessons, toBotTrust, toBrowserProvider, toCloudComputer, toComputerProvider, toDesktop, toFileStorage, toFollowUp, toInvitation, toLesson, toMcpServer, toMembership, toMemory, toMemoryKey, toMemoryStatus, toMessage, toModel, toModelProvider, toOffer, toOrg, toOwnApi, toRoutine, toSkill, toSkillDetail, toSkillPreview, toTemplate, toThread, toUndoAnswer, toUsage, toUser, toWebhook } from "./api/map";
import { formatBytes } from "@/lib/format";
import { jpegName, smallerPhoto } from "@/lib/photos";
import { isInUse, noteUse, onBackInUse } from "@/lib/in-use";
import { askEvery, isQuiet, onStirred, quietDependsOn, stir } from "@/lib/quiet";
import { type ActiveRun, applyRunEvent, continueStoppedRun, retryReply, typingId, unheardWaits, type UnheardWait, upsertApproval, upsertFollowUp, withActiveRuns, withKnownWait, withPreview, withTurn, withUnansweredRuns, withUnheardWaits, withWaitingApprovals, type WorkRound } from "./api/run-events";
import type { ApiCheckers, ApiLesson, ApiMe, ApiMessage, ApiRunEvent, ApiThread, ApiThreadRuns, ApiTracing } from "./api/types";
import { isTaskOpen, taskPreview, withTaskChangeIn, type TaskChange } from "@/lib/tasks";
import * as chiefDemo from "./mock/chief-demo";
import * as helpersDemo from "./mock/helpers-demo";
import * as mock from "./mock/fixtures";
import * as mockLessons from "./mock/lessons-demo";
import * as mockOffers from "./mock/offers-demo";
import * as mockTrust from "./mock/trust";
import * as waitingDemo from "./mock/waiting-demo";
import type {
  AccountConnection, AccountConnectionList, AppUpdate, Approval, ApprovalHistory, ApprovalStatus, AwayItem, AwayReport, DailyEmail, LatestDecision, PromotionAnswer, RememberRule, Bot, BotBrowser, BotFile, BotFileList, BrowserInput, BrowserLoad, BrowserProviderLoad, BotLessonsLoad, BotToolChange, BotTools, BotTrust, BotTrustLoad, Checker, CheckerLoad, CloudComputer, CloudComputerLoad, ComputerCommand, ComputerInput, ComputerProviderLoad, Delivery, Tracing, TracingInput, TracingLoad, VoiceLoad, ConnectionOwner, FilePart, HistoryRetentionDays, Invitation, McpServerInput, McpServerList, McpToolChoice, MemoryItem, MemoryKeyLoad, MemoryKeyProvider, MemoryList, MemoryStatus, Membership, Message, MessagePart, Model, ModelListProblem, ModelProvider, Org, OwnApi, OwnApiInput, OwnApiList, OwnApiTest,
  DefaultModel, Desktop, DesktopList, FollowUp, Lesson, LessonAnswer, LocalAgentsState, LocalTurn, Offer, Participant, PluginList, Routine, SecurityLevel, ServerConnectorList, StorageLoad, TemplateList, Thread, UsageSummary, User,
  PushKinds, PushSettings, MySlack, SlackCode, SlackKeys, SlackTeam,
  FoundSkill, Helper, Skill, SkillDetail, SkillInput, SkillLibrary, SkillPreview, SlashCommand, UndoAnswer, Webhook, WebhookList,
} from "./types";

/** What you fill in to create a bot; the rest (id, handle, status…) is filled in for you. */
export type NewBotInput = Pick<
  Bot,
  "name" | "role" | "description" | "avatarColor" | "modelId" | "securityLevel" | "computerMode" | "instructions" | "monthlyBudgetUsd"
> & Partial<Pick<Bot, "memoryEnabled" | "checksEnabled" | "carriesOn" | "computer" | "browserOnComputer" | "backupModelId" | "maxSteps" | "maxMinutes">>;

/** What you pick to start a group chat. You're in it anyway, so leave yourself out of `userIds`. */
export interface NewGroupInput {
  title: string;
  botIds: string[];
  userIds: string[];
  /** One of `botIds`; left out, the first bot picked leads. */
  leadBotId?: string;
}

/** What you fill in to create a routine. */
export type NewRoutineInput = Pick<Routine, "botId" | "name" | "description" | "schedule" | "steps" | "enabled">
  /* API: when it runs (5 fields) and in which time zone (defaults to this browser's). */
  & Partial<Pick<Routine, "cron" | "timezone">>;

/** "unknown" until the browser has checked for a saved session (first render, server). */
export type AuthStatus = "unknown" | "signed-in" | "signed-out";
/** Who may create an account on this server (the API's SIGNUP_MODE). */
export type SignUpMode = "open" | "invite-only" | "closed";

/** Whether a chat's messages have arrived from the API, and whether there are older ones to load. */
export interface ThreadLoad {
  status: "loading" | "ready" | "error";
  hasOlder: boolean;
}

/** What an action that can fail returns: screens show `error` as is. */
export type ActionResult = { ok: true } | { ok: false; error: string };

/** An upload: the file as saved (its id is what a chat message attaches), or why not. */
/** `madeSmaller`: a photo that was too big as it was, so a smaller copy was saved. */
export type UploadResult = { ok: true; file: BotFile; madeSmaller?: boolean } | { ok: false; error: string };

/**
 * Deciding an approval: `conflict` when someone decided first or it expired (the card now shows
 * what happened, and `status` says what that was), `invalid` when the edited fields don't fit
 * the action (`error` says which). Any other failure leaves it waiting, so an edit can be kept.
 */
export type DecideResult =
  | { ok: true }
  | { ok: false; error: string; reason?: "conflict" | "invalid"; status?: ApprovalStatus };

/** True when the mock data is in use: there's no API to talk to, or you're a guest. */
const isDemo = (s: Pick<State, "guest">) => apiBaseUrl() === "" || s.guest;
export const isDemoMode = () => isDemo(state);

const NO_TRACING: Tracing = { region: "us", project: "botdesk", enabled: false, hideContents: false };
const VOICE_NEEDS_AN_ACCOUNT = "Voice works with an account: it uses your organization's OpenAI or Groq key.";

/** The away report as last loaded: a failed refresh keeps the one in front of you. */
export interface AwayLoad {
  status: "loading" | "ready" | "error";
  report?: AwayReport;
}

interface State {
  /** The current organization: everything below belongs to it. */
  org: typeof mock.org;
  /** Every organization you belong to, for the org switcher. */
  orgs: Membership[];
  users: typeof mock.users;
  /** Invites sent but not yet accepted. API only: in the mock, invites join at once. */
  invitations: Invitation[];
  currentUserId: string;
  authStatus: AuthStatus;
  /** Exploring the demo without an account. Nothing is saved, and the API is never called. */
  guest: boolean;
  /** API only: true while the server's database doesn't answer (ADR 0061). Nothing is lost, and it's asked again by itself. */
  databaseAway: boolean;
  /** API only: the server's worker is only there for work (ADR 0061), so a message may first wait until it's up. */
  workerSleeps: boolean;
  /** MOCK: email → password. Replaced by Better Auth on the API. */
  passwords: Record<string, string>;
  bots: Bot[];
  /** True while the current org's bots and chats are on their way from the API. */
  botsLoading: boolean;
  threads: Thread[];
  messages: Message[];
  /** API only: which chats' messages have been loaded. The mock has them all from the start. */
  threadLoads: Record<string, ThreadLoad>;
  /** Bot replies in progress. The mock fakes most replies without these; its Chief demo has one. */
  runs: ActiveRun[];
  /** API only: runs seen finish, so a late event can't revive one (see api/run-events.ts). */
  endedRunIds: string[];
  /** The newest state heard for each handed-off Task (ADR 0014), so its card never moves backwards. */
  taskChanges: Record<string, TaskChange>;
  approvals: Approval[];
  /** API only: how far back the Approvals page has paged, by bot filter ("all" or a bot's id). */
  approvalHistory: Record<string, ApprovalHistory>;
  /** "While you were away" on Home: what your bots did since you were last here. */
  away: AwayLoad;
  /** The same report as a daily email. Null until loaded. */
  dailyEmail: DailyEmail | null;
  /** Notifications on your phones and browsers (ADR 0048). Null until loaded. */
  push: PushSettings | null;
  /** The organization's Slack app (ADR 0063). Null until loaded. */
  slackTeam: SlackTeam | null;
  /** Your own connection to it. Null until loaded. */
  mySlack: MySlack | null;
  /** Each bot's record: what it does by itself and what it asks for (ADR 0041), by bot id, once asked for. */
  botTrust: Record<string, BotTrustLoad>;
  connectors: typeof mock.connectors;
  /** API only: the plugins the server loaded (Connect apps). The demo has none. */
  plugins: PluginList;
  connections: typeof mock.connections;
  /** Connect apps on the API: the server's connectors (GET /connectors). The demo uses `connectors`. */
  serverConnectors: ServerConnectorList;
  /** Accounts connected to connectors, as the API shows them (the demo: Ali's Gmail). */
  accounts: AccountConnectionList;
  /** The organization's MCP servers (API only; the demo has none). */
  mcpServers: McpServerList;
  /** The apps the organization connected by the address of their API. */
  ownApis: OwnApiList;
  /** Each bot's Tools tab (which plugins it uses, through which account), by bot id. */
  botTools: Record<string, BotTools>;
  /** The follow-ups you've seen or have waiting (ADR 0054). A chat's own load as it opens, all waiting ones for the lists. */
  followUps: FollowUp[];
  /** The chats whose follow-ups were asked for and answered. */
  followUpsLoaded: ReadonlySet<string>;
  /** What people taught the bots, as far as you've seen it on a card or a bot's page (ADR 0062). */
  lessons: Lesson[];
  /** The chats whose lessons were asked for and answered. */
  lessonsLoaded: ReadonlySet<string>;
  /** What each bot was taught and whether it helps, by bot id, once its page asked for it. */
  botLessons: Record<string, BotLessonsLoad>;
  offers: Offer[];
  /** The chats whose offers were asked for and answered. */
  offersLoaded: ReadonlySet<string>;
  routines: typeof mock.routines;
  /** API only: true while the org's routines are on their way. */
  routinesLoading: boolean;
  /** Models & keys: the live model list of every connected provider, and the providers themselves. */
  models: Model[];
  modelProviders: ModelProvider[];
  /** My keys: your own key per built-in provider in this org, which only your runs use. Null until loaded. */
  myKeys: ModelProvider[] | null;
  /** Connected providers whose model list couldn't be fetched last time. */
  modelProblems: ModelListProblem[];
  /** What a bot without a model of its own uses today, for you; null = nothing. The demo works it out (`demoDefaultModel`). */
  defaultModel: DefaultModel | null;
  /** API only: true while providers and models are on their way. */
  modelsLoading: boolean;
  /** MOCK: every memory of every bot. On the API, memories are loaded per bot into `memoryLists`. */
  memories: MemoryItem[];
  /** Each bot's memories as last loaded (or searched), by bot id. */
  memoryLists: Record<string, MemoryList>;
  /** Whether bots can remember here. Null until the API has said. */
  memoryStatus: MemoryStatus | null;
  /** Settings → Memory: the org's own key for memory (OpenAI or Gemini), if it has one. */
  memoryKey: MemoryKeyLoad;
  /** Settings → Usage & budgets. Each bot's own spend is on the bot. */
  usage: UsageSummary;
  /** API only: true while the usage report is on its way. */
  usageLoading: boolean;
  /** API only: each bot's spend this month, by bot id, so bots loaded after the report still show it. */
  spentByBot: Record<string, number>;
  /** What typing `/` in a chat offers (the API's list; `loadSlashCommands`). */
  slashCommands: SlashCommand[];
  /** The marketplace. On the API it loads once you're signed in (the same for every organization). */
  templates: TemplateList;
  /** The organization's Skills library (ADR 0025). */
  skills: SkillLibrary;
  /** Each bot's webhooks (ADR 0027), by bot id, as last loaded. */
  webhooks: Record<string, WebhookList>;
  /** Settings → Computers: where the org keeps bots' files. */
  storage: StorageLoad;
  /** Each bot's files as last loaded, by bot id. The demo starts with Inbox Manager's. */
  fileLists: Record<string, BotFileList>;
  /** Each bot's browser as last seen, by bot id (the bot details' Computer tab). */
  browsers: Record<string, BrowserLoad>;
  /** Settings → Computers: where the org's bots' browsers run. */
  browserProvider: BrowserProviderLoad;
  /** Settings → Computers: who rents the org's cloud computers, with its key (ADR 0020). */
  computerProvider: ComputerProviderLoad;
  /** Each cloud bot's computer as last seen, by bot id (the bot details' Computer tab). */
  computers: Record<string, CloudComputerLoad>;
  /** Whether the composer's microphone works for you, and with which model (ADR 0021). */
  voice: VoiceLoad;
  /** Settings → Models & keys: which other companies' AIs may check bots' work (ADR 0041). */
  checkers: CheckerLoad;
  /** Settings → Models & keys: LangSmith tracing of the org's runs (ADR 0023). */
  tracing: TracingLoad;
  /** Your linked desktops (ADR 0033): yours in every org, so they load with you, not with the org. */
  desktops: DesktopList;
}

/** No usage yet (API mode, before the report arrives). Defined here: the seeds below run at import. */
const EMPTY_USAGE: UsageSummary = { days: [], monthToDateUsd: 0, unpricedTokens: 0 };

function seed(): State {
  return {
    org: mock.org,
    orgs: [{ ...mock.org, role: mock.users.find((u) => u.id === mock.currentUserId)!.role }],
    users: mock.users,
    invitations: [],
    currentUserId: mock.currentUserId,
    authStatus: "unknown",
    guest: false,
    databaseAway: false,
    workerSleeps: false,
    passwords: mock.mockPasswords,
    bots: mock.bots,
    botsLoading: false,
    threads: mock.threads,
    messages: mock.messages,
    threadLoads: {},
    runs: [waitingDemo.run], // MOCK: Talent Scout waits for a Claude limit
    endedRunIds: [],
    taskChanges: {},
    approvals: mock.approvals,
    approvalHistory: {},
    away: { status: "ready", report: mock.awayReport },
    // MOCK: nothing sends email without a server.
    dailyEmail: { available: false, minute: null, confirmed: false },
    push: mock.push,
    slackTeam: mock.slackTeam,
    mySlack: mock.mySlack,
    botTrust: {},
    connectors: mock.connectors,
    plugins: { status: "ready", items: [] },
    connections: mock.connections,
    serverConnectors: { status: "ready", items: [] },
    accounts: { status: "ready", items: mock.accountConnections },
    mcpServers: { status: "ready", items: [] },
    ownApis: { status: "ready", items: mock.ownApis },
    botTools: {},
    followUpsLoaded: new Set(),
    followUps: [], // MOCK: their times count from now, so they're filled in when a screen asks (`loadFollowUps`)
    lessons: mockLessons.lessons,
    lessonsLoaded: new Set(),
    botLessons: {},
    offers: mockOffers.offers(mock.ago),
    offersLoaded: new Set(),
    routines: mock.routines,
    routinesLoading: false,
    // MOCK: the demo's providers, and the ready tools on Ali's PC ("On your computer").
    models: [...mock.models, ...localAgentModels(mock.desktops)],
    modelProviders: mock.modelProviders,
    // MOCK: every built-in provider of the demo, none with a key of yours yet.
    myKeys: notConnected(mock.modelProviders.filter((p) => p.kind !== "custom")),
    modelProblems: [],
    defaultModel: null,
    modelsLoading: false,
    memories: mock.memories,
    memoryLists: {},
    memoryStatus: { enabled: true },
    // MOCK: no key of its own; the demo's memory works anyway.
    memoryKey: { status: "ready", current: {} },
    usage: mockUsage(),
    usageLoading: false,
    spentByBot: {},
    slashCommands: mock.slashCommands,
    templates: { status: "ready", items: mock.templates },
    skills: { status: "ready", items: mock.skills },
    webhooks: {},
    storage: { status: "ready", current: mock.storage },
    fileLists: demoFileLists(),
    browsers: {},
    browserProvider: { status: "ready", current: { provider: "local", projectId: "", localAvailable: true } },
    // MOCK: no provider; cloud computers need an account (the Orgo key is the organization's own).
    computerProvider: { status: "ready", current: {} },
    computers: {},
    // MOCK: voice is written down by a speech model on the API with your own key.
    voice: { status: "ready", current: { available: false, message: VOICE_NEEDS_AN_ACCOUNT } },
    checkers: { status: "ready", checkers: mock.checkers },
    tracing: { status: "ready", current: NO_TRACING },
    desktops: { status: "ready", items: mock.desktops },
  };
}

/**
 * Before the API answers, in API mode: nothing yet, and no demo data either. The org and
 * user are blank stand-ins (screens behind the auth gate still prerender and read them).
 */
function apiSeed(): State {
  const blankUser: User = { id: "", name: "", email: "", handle: "", role: "member", presence: "online" };
  return {
    ...seed(),
    org: { id: "", name: "", slug: "", defaultSecurityLevel: "ask-before-acting", maxSecurityLevel: "autonomous", historySummaries: true, historyRetentionDays: null, defaultModelId: null, checkersAnswered: true },
    orgs: [],
    users: [blankUser],
    currentUserId: "",
    passwords: {},
    bots: [],
    botsLoading: true,
    threads: [],
    messages: [],
    runs: [],
    approvals: [],
    approvalHistory: {},
    away: { status: "loading" },
    dailyEmail: null,
    push: null,
    slackTeam: null,
    mySlack: null,
    botTrust: {},
    followUps: [],
    followUpsLoaded: new Set(),
    lessons: [],
    lessonsLoaded: new Set(),
    botLessons: {},
    offers: [],
    offersLoaded: new Set(),
    routines: [],
    routinesLoading: true,
    plugins: { status: "loading", items: [] },
    serverConnectors: { status: "loading", items: [] },
    accounts: { status: "loading", items: [] },
    mcpServers: { status: "loading", items: [] },
    ownApis: { status: "loading", items: [] },
    botTools: {},
    memories: [],
    memoryStatus: null,
    memoryKey: { status: "loading" },
    models: [],
    modelProviders: [],
    myKeys: null,
    usage: EMPTY_USAGE,
    usageLoading: true,
    slashCommands: [],
    templates: { status: "loading", items: [] },
    skills: { status: "loading", items: [] },
    webhooks: {},
    storage: { status: "loading" },
    fileLists: {},
    browsers: {},
    browserProvider: { status: "loading" },
    computerProvider: { status: "loading" },
    computers: {},
    voice: { status: "loading" },
    checkers: { status: "loading" },
    tracing: { status: "loading" },
    desktops: { status: "loading", items: [] },
  };
}

/** Where the store starts, and where signing out of the demo goes back to. */
const initialState = (): State => (apiBaseUrl() ? apiSeed() : seed());

let state: State = initialState();
/**
 * What the server rendered with, which is also what the browser must hydrate with, however far
 * the browser's own state has moved on by then (a Suspense boundary can hydrate after the
 * session is restored). In API mode it has no demo data, so the chat list shows its skeleton.
 */
const serverState = state;
const listeners = new Set<() => void>();

function set(updater: (s: State) => State) {
  state = updater(state);
  listeners.forEach((l) => l());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

const getSnapshot = () => state;
const getServerSnapshot = () => serverState;

/** The whole state, read once. For tests and debugging only: screens use the hooks below. */
export const getStoreSnapshot = () => state;

function shallowEqual(a: unknown, b: unknown) {
  if (Object.is(a, b)) return true;
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => Object.is(v, b[i]));
  if (isPlainObject(a) && isPlainObject(b)) {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every((key) => Object.is(a[key], b[key]));
  }
  return false;
}

/** `{…}` made by a selector (not an array, a Date or a class), so it can be compared field by field. */
function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && Object.getPrototypeOf(value) === Object.prototype;
}

/**
 * Subscribe to a slice of state. Selectors may return new arrays (e.g. `filter`);
 * results are shallow-compared so components only re-render when the slice changes.
 */
export function useStore<T>(selector: (s: State) => T): T {
  const last = useRef<{ value: T } | null>(null);
  const read = useCallback(
    (s: State) => {
      const next = selector(s);
      if (last.current && shallowEqual(last.current.value, next)) return last.current.value;
      last.current = { value: next };
      return next;
    },
    [selector],
  );
  return useSyncExternalStore(
    subscribe,
    () => read(getSnapshot()),
    () => read(getServerSnapshot()),
  );
}

const id = () => Math.random().toString(36).slice(2, 10);
const now = () => new Date().toISOString();


/* ---------- Session ----------
 * On the API the session is an httpOnly cookie the browser sends for us. In the mock,
 * the signed-in user is remembered in localStorage instead.
 */
const SESSION_KEY = "botdesk.session";

function saveMockSession(user: User | null) {
  try {
    if (user) localStorage.setItem(SESSION_KEY, JSON.stringify({ user }));
    else localStorage.removeItem(SESSION_KEY);
  } catch {}
}

function startMockSession(user: User) {
  set((st) => ({
    ...st,
    users: st.users.some((u) => u.id === user.id) ? st.users : [...st.users, user],
    currentUserId: user.id,
    authStatus: "signed-in",
  }));
  saveMockSession(user);
}

/** The API's message when it has one; screens show it to people as is. */
/*
 * Reads that several parts of the app ask for at once (a page loading what the session just
 * loaded, the approvals poll and a chat's events, React's development double effects) share one
 * request: the same read asked for while it's on its way gets that request, and one that came back
 * less than `freshMs` ago isn't asked again. A change clears it (`forgetLoad`), so what you just
 * saved is always read again. Cleared when the org or the session changes.
 */
const loads = new Map<string, { promise: Promise<unknown>; doneAt: number | null }>();

function loadOnce<T>(key: string, freshMs: number, run: () => Promise<T>): Promise<T> {
  const hit = loads.get(key);
  if (hit && (hit.doneAt === null || Date.now() - hit.doneAt < freshMs)) return hit.promise as Promise<T>;
  const entry: { promise: Promise<T>; doneAt: number | null } = { promise: Promise.resolve(undefined as T), doneAt: null };
  entry.promise = run().finally(() => {
    entry.doneAt = Date.now();
  });
  loads.set(key, entry);
  return entry.promise;
}

/** Forget shared reads whose key starts with `prefix` (all of them without one). */
export function forgetLoad(prefix = ""): void {
  for (const key of [...loads.keys()]) if (key.startsWith(prefix)) loads.delete(key);
}

function failure(error: unknown): { ok: false; error: string } {
  return { ok: false, error: error instanceof ApiError ? error.message : "Something went wrong. Try again." };
}

/* The organization you last chose is remembered per browser, like Slack and Linear do. */
const ORG_KEY = "botdesk.org";

function rememberOrg(orgId: string) {
  try {
    localStorage.setItem(ORG_KEY, orgId);
  } catch {}
}

function rememberedOrgId() {
  try {
    return localStorage.getItem(ORG_KEY);
  } catch {
    return null;
  }
}

/** The organization a link opens (`/home?org=…` in the daily email), also when you sign in on the way there. */
function orgInAddress() {
  const params = new URLSearchParams(location.search);
  return params.get("org") ?? new URLSearchParams(params.get("next")?.split("?")[1]).get("org");
}

/** You chose another one since: a reload mustn't take you back to the link's. */
function dropOrgFromAddress() {
  const url = new URL(location.href);
  if (!url.searchParams.has("org")) return;
  url.searchParams.delete("org");
  history.replaceState(null, "", `${url.pathname}${url.search}`);
}

/** Signed in on the API: you, in the organization the link is about, or the one you used last here (else your first). */
function startApiSession(me: ApiMe) {
  const orgs = me.organizations.map(toMembership);
  const linked = orgs.find((o) => o.id === orgInAddress());
  const org = linked ?? orgs.find((o) => o.id === rememberedOrgId()) ?? orgs[0];
  if (linked && linked.id !== rememberedOrgId()) void messageCache.clear(); // another one's chats, as in `switchToOrg`
  const user = toUser(me.user, org?.role ?? "member");
  set((st) => ({ ...st, orgs, users: [user], invitations: [], currentUserId: user.id, authStatus: "signed-in", desktops: { status: "loading", items: [] }, push: null, workerSleeps: me.workerSleeps ?? false }));
  if (org) enterOrg(org);
  keepTimeZone(me);
}

/**
 * Tells the API your browser's time zone when it changed (a new account, a trip), so your bots know what
 * "today" and "tomorrow" mean where you are. Quietly: if it can't be saved, the next visit tries again.
 */
function keepTimeZone({ user }: ApiMe) {
  const timezone = browserTimeZone();
  if (user.timezone === undefined || user.timezone === timezone) return; // undefined: an older API
  authApi.updateProfile({ timezone }).catch(() => {});
}

/**
 * Makes `org` the current organization: drops what belonged to the previous one,
 * then loads this one's people. Until they arrive, the member list shows only you.
 */
function enterOrg(org: Membership) {
  rememberOrg(org.id);
  closeChatStreams();
  set((st) => ({
    ...st,
    org: toOrg(org),
    users: st.users.filter((u) => u.id === st.currentUserId).map((u) => ({ ...u, role: org.role })),
    invitations: [],
    bots: [],
    threads: [],
    // The demo's chats, approvals, routines and memories belong to the demo bots, not to this org.
    messages: [],
    threadLoads: {},
    runs: [],
    endedRunIds: [],
    taskChanges: {},
    approvals: [],
    approvalHistory: {},
    botTrust: {},
    models: [],
    modelProviders: [],
    myKeys: null,
    away: { status: "loading" },
    dailyEmail: null,
    slackTeam: null,
    mySlack: null,
    modelProblems: [],
    defaultModel: null,
    modelsLoading: true,
    followUps: [],
    followUpsLoaded: new Set(),
    lessons: [],
    lessonsLoaded: new Set(),
    botLessons: {},
    offers: [],
    offersLoaded: new Set(),
    routines: [],
    routinesLoading: true,
    plugins: { status: "loading", items: [] },
    serverConnectors: { status: "loading", items: [] },
    accounts: { status: "loading", items: [] },
    mcpServers: { status: "loading", items: [] },
    ownApis: { status: "loading", items: [] },
    botTools: {},
    memories: [],
    memoryLists: {},
    memoryStatus: null,
    memoryKey: { status: "loading" },
    botsLoading: true,
    usage: EMPTY_USAGE,
    usageLoading: true,
    spentByBot: {},
    // The same for every org, but the demo's never stay (the API's are fetched again, a small list).
    slashCommands: [],
    templates: { status: "loading", items: [] },
    skills: { status: "loading", items: [] },
    webhooks: {},
    storage: { status: "loading" },
    fileLists: {},
    browsers: {},
    browserProvider: { status: "loading" },
    computerProvider: { status: "loading" },
    computers: {},
    voice: { status: "loading" },
    checkers: { status: "loading" },
    tracing: { status: "loading" },
  }));
  forgetLoad();
  void loadOrgPeople(org);
  void loadBotsAndChats(org);
  void loadModelCatalog(org.id);
  void loadUsage(org.id);
  void loadRoutines(org.id);
  void loadTemplates();
}

/**
 * A setting saved for organization `orgId`: into its entry in your list, and into the current
 * organization only if it's still that one (you may have switched while the save was on its way).
 */
function withOrgChange(st: State, orgId: string, change: Partial<Org>): State {
  return {
    ...st,
    org: st.org.id === orgId ? { ...st.org, ...change } : st.org,
    orgs: st.orgs.map((o) => (o.id === orgId ? { ...o, ...change } : o)),
  };
}

/** Going to another organization (switching, joining, creating one): the chats kept on this device go. */
function switchToOrg(org: Membership) {
  void messageCache.clear();
  dropOrgFromAddress();
  enterOrg(org);
}

/** The marketplace's templates (`GET /templates`): the same for every org on this server. */
async function loadTemplates() {
  set((st) => ({ ...st, templates: { ...st.templates, status: "loading" } }));
  const listed = await templateApi.list().catch(() => null);
  if (isDemoMode()) return; // left for the demo meanwhile: it has its own
  set((st) => ({ ...st, templates: listed ? { status: "ready", items: listed.map(toTemplate) } : { ...st.templates, status: "error" } }));
}

/** The org's routines (each with its schedule, next run and how the last one went). */
async function loadRoutines(orgId: string) {
  const routines = await routineApi.list(orgId).catch(() => null);
  set((st) => (st.org.id !== orgId ? st : { ...st, routines: routines?.map(toRoutine) ?? st.routines, routinesLoading: false }));
}

/**
 * The org's bots and your chats. Every bot has a DM in the sidebar, so a bot you haven't
 * talked to yet (say, a teammate just hired it) gets its DM opened here, once.
 */
async function loadBotsAndChats(org: Membership) {
  const [apiBots, apiThreads] = await Promise.all([
    botApi.list(org.id).catch(() => null),
    threadApi.list(org.id).catch(() => null),
  ]);
  const bots = withSpend(apiBots?.map(toBot) ?? [], state.spentByBot);
  const threads = apiThreads ?? [];
  const withoutDm = bots.filter((b) => !directChat(threads, b.id));
  const opened = await Promise.all(withoutDm.map((b) => threadApi.openDm(org.id, b.id).catch(() => null)));

  set((st) => {
    if (st.org.id !== org.id) return st; // switched org while loading
    const all = [...threads, ...opened.filter((t): t is ApiThread => t !== null)];
    const spent = withSpend(bots, st.spentByBot); // the usage report may have come in meanwhile
    return { ...st, bots: spent, threads: all.map((t) => withBotName(toThread(t), spent)), botsLoading: false };
  });
}

/*
 * A DM is named after its bot. The API names it once, when the chat starts, and keeps
 * that title when the bot is renamed, so the bot's current name is used instead. One that
 * began in Slack is named after what it's about.
 */
function withBotName(thread: Thread, bots: Bot[]): Thread {
  const bot = thread.kind === "dm" && !thread.beganIn ? bots.find((b) => b.id === thread.botId) : undefined;
  return bot ? { ...thread, title: bot.name } : thread;
}

/** Members, plus pending invites for admins. */
async function loadOrgPeople(org: Membership) {
  const canManage = org.role !== "member";
  const [members, invitations] = await Promise.all([
    orgApi.members(org.id).catch(() => null),
    canManage ? inviteApi.list(org.id).catch(() => null) : Promise.resolve([]),
  ]);
  set((st) => {
    if (st.org.id !== org.id) return st; // signed out or switched org while loading
    const users = members?.map((m) => toUser(m, m.role)) ?? st.users;
    const me = st.users.find((u) => u.id === st.currentUserId);
    return {
      ...st,
      users: me && !users.some((u) => u.id === me.id) ? [me, ...users] : users,
      invitations: invitations?.map(toInvitation) ?? st.invitations,
    };
  });
}

/* ---------- Guest mode ----------
 * A guest is Ali in the demo team, for this browser session only (sessionStorage), so a
 * reload keeps you exploring but closing the tab ends it. Entering and leaving both start
 * from fresh mock data, so a real account never sees demo data or the other way round.
 */
const GUEST_KEY = "botdesk.guest";

function rememberGuest(isGuest: boolean) {
  try {
    if (isGuest) sessionStorage.setItem(GUEST_KEY, "1");
    else sessionStorage.removeItem(GUEST_KEY);
  } catch {}
}

function wasGuest() {
  try {
    return sessionStorage.getItem(GUEST_KEY) === "1";
  } catch {
    return false;
  }
}

function startGuestSession() {
  cancelMockTimers();
  set(() => ({ ...seed(), guest: true, authStatus: "signed-in" }));
  rememberGuest(true);
}

function leaveGuestMode() {
  cancelMockTimers();
  set(() => initialState());
  rememberGuest(false);
}

/* ---------- A server without its database ----------
 * Any answer can say that it's away, and any answer that needed it that it's back. Meanwhile this page asks by
 * itself, because nothing else on it may.
 */
const DATABASE_RETRY_MS = 15_000;
let stopAskingForDatabase = () => {};

onDatabaseHeard((answers) => {
  if (state.databaseAway === !answers) return;
  set((st) => ({ ...st, databaseAway: !answers }));
  stopAskingForDatabase();
  if (!answers) stopAskingForDatabase = askEvery(DATABASE_RETRY_MS, askForDatabase);
  else for (const catchUp of openChats.values()) catchUp(); // their streams ended with it
});

function askForDatabase() {
  if (!state.databaseAway) return stopAskingForDatabase(); // you went to the demo meanwhile
  if (document.visibilityState !== "visible") return;
  if (state.authStatus === "unknown") void authActions.restoreSession();
  else void authApi.me().catch(() => {}); // whatever it answers, `onDatabaseHeard` hears it
}

/* restoreSession can be asked for twice at once (auth gate + sign-in page); share one request. */
let restoring: Promise<void> | null = null;

const mockAuth = {
  restoreSession() {
    try {
      const saved = JSON.parse(localStorage.getItem(SESSION_KEY) ?? "null") as { user?: User; userId?: string } | null;
      const user = saved?.user ?? state.users.find((u) => u.id === saved?.userId);
      if (user) return startMockSession(user);
    } catch {}
    set((st) => ({ ...st, authStatus: "signed-out" }));
  },

  signIn(email: string, password: string): ActionResult {
    const user = state.users.find((u) => u.email.toLowerCase() === email.trim().toLowerCase());
    if (!user || state.passwords[user.email] !== password) return { ok: false, error: "That email and password don't match." };
    startMockSession(user);
    return { ok: true };
  },

  signUp(input: { name: string; email: string; password: string }): ActionResult {
    const email = input.email.trim().toLowerCase();
    if (state.users.some((u) => u.email.toLowerCase() === email)) return { ok: false, error: "An account with this email already exists. Sign in instead." };
    if (input.password.length < 8) return { ok: false, error: "Use at least 8 characters for your password." };

    const user: User = {
      id: `u_${id()}`, name: input.name.trim(), email,
      handle: makeHandle(input.name, [...state.users.map((u) => u.handle), ...state.bots.map((b) => b.handle)]),
      role: "admin", presence: "online",
    };
    set((st) => ({ ...st, passwords: { ...st.passwords, [email]: input.password } }));
    startMockSession(user);
    return { ok: true };
  },
};

/** True while signing out: nothing more is saved to the device cache (it's being cleared). */
let signingOut = false;

/**
 * However the API session ended (Sign out, an expired session, a password reset that signs out
 * every device): the chats kept on this device go with it.
 */
function signedOutOfApi() {
  void messageCache.clear();
  set((st) => ({ ...st, authStatus: "signed-out" }));
}

/*
 * Auth actions are async because the API is. In the mock they finish before their first
 * `await`, so the state is already updated when the call returns.
 */
const authActions = {
  /** Called once when the app loads: are we already signed in on this device? */
  async restoreSession(): Promise<void> {
    if (wasGuest()) return startGuestSession();
    if (isDemoMode()) return mockAuth.restoreSession();
    restoring ??= authApi
      .me()
      .then(startApiSession, (error: unknown) => {
        // Nobody can tell yet whether you're signed in: your chats stay on this device, and it's asked again.
        if (error instanceof ApiError && error.code === DATABASE_UNAVAILABLE) return;
        signedOutOfApi(); // an expired session included
      })
      .finally(() => (restoring = null));
    return restoring;
  },

  /** "Explore the demo": look around as Ali in the demo team, without an account. */
  async enterGuestMode(): Promise<void> {
    startGuestSession();
  },

  /**
   * "Try the demo" on the landing page, which anyone can open: someone already signed in on
   * this device goes back to their own team; everyone else explores the demo as a guest.
   */
  async openDemo(): Promise<void> {
    if (state.authStatus === "unknown") await authActions.restoreSession();
    if (state.authStatus !== "signed-in") startGuestSession();
  },

  async signIn(email: string, password: string): Promise<ActionResult> {
    if (state.guest) leaveGuestMode();
    if (isDemoMode()) return mockAuth.signIn(email, password);
    try {
      signedInHere = true;
      startApiSession(await authApi.signIn(email.trim(), password));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** With `inviteToken` (from an invite link) the new account joins that organization instead of getting its own. */
  async signUp(input: { name: string; email: string; password: string; inviteToken?: string }): Promise<ActionResult> {
    if (state.guest) leaveGuestMode();
    if (isDemoMode()) return mockAuth.signUp(input); // MOCK: no invites, so the token is ignored.
    try {
      signedInHere = true;
      startApiSession(await authApi.signUp({ ...input, name: input.name.trim(), email: input.email.trim() }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  async signOut(): Promise<void> {
    if (state.guest) {
      leaveGuestMode();
      return set((st) => ({ ...st, authStatus: "signed-out" }));
    }
    closeChatStreams();
    if (isDemoMode()) {
      saveMockSession(null);
      return set((st) => ({ ...st, authStatus: "signed-out" }));
    }
    signingOut = true; // no chat is saved to this device from now on (see cacheMessages)
    void messageCache.clear();
    forgetLoad();
    void forgetPushHere(); // the server forgets this device with its session
    try {
      // In the desktop app, this computer stops working for you before the session ends (ADR 0033).
      await unlinkThisComputerOnSignOut();
      // Signed out here even if the API can't be reached; the cookie expires on its own.
      await authApi.signOut().catch(() => {});
    } finally {
      signedOutOfApi();
      signingOut = false;
    }
  },

  /** Ask for a reset link. The answer never says whether the email has an account. */
  async requestPasswordReset(email: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: true }; // MOCK: nothing is sent.
    try {
      await authApi.forgotPassword(email.trim());
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Set a new password from an emailed reset link. The API signs out every device, this one too. */
  async resetPassword(token: string, password: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: true }; // MOCK: there are no reset links without the API.
    try {
      await authApi.resetPassword(token, password);
      signedOutOfApi();
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Join the organization an invite link is for, and switch to it. API only. */
  async acceptInvitation(token: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "Invite links work once botdesk is connected to its API." };
    try {
      const org = toMembership(await inviteApi.accept(token));
      set((st) => ({ ...st, orgs: [...st.orgs.filter((o) => o.id !== org.id), org] }));
      switchToOrg(org);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },
};

/* ---------- Organization and members ---------- */

const orgActions = {
  /** Open another of your organizations. Its members, invites and bots replace the current ones. */
  async switchOrg(orgId: string): Promise<void> {
    const org = state.orgs.find((o) => o.id === orgId);
    if (!org || org.id === state.org.id || isDemoMode()) return;
    switchToOrg(org);
  },

  async updateOrg(patch: Partial<Pick<Org, "name" | "slug">>): Promise<ActionResult> {
    if (isDemoMode()) {
      set((st) => ({ ...st, org: { ...st.org, ...patch }, orgs: st.orgs.map((o) => (o.id === st.org.id ? { ...o, ...patch } : o)) }));
      return { ok: true };
    }
    try {
      const saved = toMembership(await orgApi.update(state.org.id, patch));
      set((st) => ({ ...st, org: toOrg(saved), orgs: st.orgs.map((o) => (o.id === saved.id ? saved : o)) }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** The security level new bots start at. Owners and admins; the API refuses members. */
  async setDefaultSecurityLevel(level: SecurityLevel): Promise<ActionResult> {
    const orgId = state.org.id;
    let saved = level;
    if (!isDemoMode()) {
      try {
        saved = toOrg(await orgApi.update(orgId, { defaultSecurityLevel: level })).defaultSecurityLevel;
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => withOrgChange(st, orgId, { defaultSecurityLevel: saved }));
    return { ok: true };
  },

  /**
   * The highest level any bot here may act at (ADR 0004). Owners and admins; the API refuses
   * members. Lowering it below the default for new bots lowers the default too.
   */
  async setMaxSecurityLevel(level: SecurityLevel): Promise<ActionResult> {
    const orgId = state.org.id;
    let saved: Pick<Org, "maxSecurityLevel" | "defaultSecurityLevel"> = {
      maxSecurityLevel: level,
      defaultSecurityLevel: strictestLevel(state.org.defaultSecurityLevel, level),
    };
    if (!isDemoMode()) {
      try {
        const org = toOrg(await orgApi.update(orgId, { maxSecurityLevel: level }));
        saved = { maxSecurityLevel: org.maxSecurityLevel, defaultSecurityLevel: org.defaultSecurityLevel };
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => withOrgChange(st, orgId, saved));
    return { ok: true };
  },

  /**
   * Chat history (ADR 0019): whether bots read a summary of older messages, and after how many days
   * messages are deleted (null: never). Only what's passed changes. Owners and admins; the API refuses members.
   */
  async setChatHistory(patch: { historySummaries?: boolean; historyRetentionDays?: HistoryRetentionDays | null }): Promise<ActionResult> {
    const orgId = state.org.id;
    let saved: Pick<Org, "historySummaries" | "historyRetentionDays"> = {
      historySummaries: patch.historySummaries ?? state.org.historySummaries,
      historyRetentionDays: patch.historyRetentionDays === undefined ? state.org.historyRetentionDays : patch.historyRetentionDays,
    };
    if (!isDemoMode()) {
      try {
        const org = toOrg(await orgApi.update(orgId, patch));
        saved = { historySummaries: org.historySummaries, historyRetentionDays: org.historyRetentionDays };
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => withOrgChange(st, orgId, saved));
    return { ok: true };
  },

  /**
   * The model of bots without one of their own (ADR 0046); null lets BotDesk pick. Owners and admins;
   * the API refuses members. What it means today is read again.
   */
  async setDefaultModel(modelId: string | null): Promise<ActionResult> {
    const orgId = state.org.id;
    let saved = modelId;
    if (!isDemoMode()) {
      try {
        saved = toOrg(await orgApi.update(orgId, { defaultModelId: modelId })).defaultModelId;
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => withOrgChange(st, orgId, { defaultModelId: saved }));
    if (!isDemoMode()) await reloadModelCatalog(orgId);
    return { ok: true };
  },

  /** A new organization you own, which then becomes the current one. Needs an account (not the demo). */
  async createOrg(name: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "Creating organizations needs an account. Sign up to make your own." };
    try {
      const created: Membership = { ...toOrg(await orgApi.create({ name: name.trim() })), role: "owner" };
      set((st) => ({ ...st, orgs: [...st.orgs.filter((o) => o.id !== created.id), created] }));
      switchToOrg(created);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /**
   * On the API this creates an invite and returns its link to share (no emails yet).
   * MOCK: adds the invited person straight away.
   */
  async inviteMember(email: string, role: User["role"]): Promise<ActionResult & { inviteUrl?: string }> {
    if (isDemoMode()) {
      const name = email.split("@")[0].replace(/[._-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
      const handle = makeHandle(name, state.users.map((u) => u.handle));
      set((st) => ({ ...st, users: [...st.users, { id: `u_${id()}`, name, email, handle, role, presence: "offline" }] }));
      return { ok: true };
    }
    try {
      // Owners are made from existing members, never by invite.
      const invite = await inviteApi.create(state.org.id, { email, role: role === "owner" ? "admin" : role });
      set((st) => ({ ...st, invitations: [...st.invitations.filter((i) => i.id !== invite.id), toInvitation(invite)] }));
      return { ok: true, inviteUrl: invite.inviteUrl };
    } catch (error) {
      return failure(error);
    }
  },

  async revokeInvitation(invitationId: string): Promise<ActionResult> {
    try {
      if (!isDemoMode()) await inviteApi.revoke(state.org.id, invitationId);
      set((st) => ({ ...st, invitations: st.invitations.filter((i) => i.id !== invitationId) }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  async changeMemberRole(userId: string, role: User["role"]): Promise<ActionResult> {
    try {
      const saved = isDemoMode() ? role : (await orgApi.changeRole(state.org.id, userId, role)).role;
      set((st) => ({ ...st, users: st.users.map((u) => (u.id === userId ? { ...u, role: saved } : u)) }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  async removeMember(userId: string): Promise<ActionResult> {
    try {
      if (!isDemoMode()) await orgApi.removeMember(state.org.id, userId);
      set((st) => ({ ...st, users: st.users.filter((u) => u.id !== userId) }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },
};

/* ---------- Chats on the API ----------
 * Opening a chat loads its newest messages and follows its event stream, where your
 * messages and the bots' replies arrive (see api/run-events.ts). Closing it stops following.
 */
const PAGE_SIZE = 50;

/** Close functions for the event streams of the chats that are open, by thread id. */
const chatStreams = new Map<string, () => void>();
/** For each open chat: hear what was missed, and follow it again. */
const openChats = new Map<string, () => void>();
/** How often an open chat looks whether it's time to stop following (`lib/quiet.ts`), or to try again. */
const FOLLOW_CHECK_MS = 10_000;
/**
 * When each chat was last marked read here, so a chat list asked for before that can't undo it.
 * Times are a counter, not the clock: two things in the same millisecond still have an order.
 */
let clock = 0;
const tick = () => ++clock;
const readAt = new Map<string, number>();
/** When each chat left this browser's list (you left a group, its bot was removed), likewise. */
const removedAt = new Map<string, number>();
/** Each open chat's newest event id when it opened: its stream's events up to there are replays. */
const replayedUpTo = new Map<string, number>();
/** Per chat, the messages shown from this device's cache, until the API's page has the last word on them. */
const shownFromCache = new Map<string, Set<string>>();

function closeChatStreams() {
  chatStreams.forEach((close) => close());
  chatStreams.clear();
  leftChats.clear();
  leftChatWaits.clear();
  stopCheckingLeftChats();
  // Another org's chats, or a fresh start.
  readAt.clear();
  removedAt.clear();
  replayedUpTo.clear();
  shownFromCache.clear();
}

/** Chats that are no longer yours leave the list now; a chat list asked for before this won't bring them back. */
function dropThreads(st: State, ids: Set<string>): State {
  ids.forEach((threadId) => removedAt.set(threadId, tick()));
  return { ...st, threads: st.threads.filter((t) => !ids.has(t.id)) };
}

function followChat(orgId: string, threadId: string, after?: number): () => void {
  chatStreams.get(threadId)?.();
  const heard = (event: ApiRunEvent) => {
    stir();
    onRunEvent(orgId, event);
  };
  const close = threadApi.follow(orgId, threadId, heard, after);
  chatStreams.set(threadId, close);
  return () => {
    close();
    if (chatStreams.get(threadId) === close) chatStreams.delete(threadId);
  };
}

/* ---------- Chats you left while a bot was replying ----------
 * Only open chats have a stream, so a reply that ends after you left its chat would go unheard:
 * its bot would look busy and the chat unchanged until you came back. Such a chat is checked
 * (`GET /threads/{id}/runs?active=true`) every few seconds while this tab is in view, until its
 * runs end or wait for a person; then the chat list is asked again at once, for the reply's
 * preview and unread count. Opening the chat again hands it back to its stream.
 */

/** How often a chat you left while a bot was replying there is checked. */
export const LEFT_CHAT_CHECK_MS = 3_000;
/** A bot whose local turn waits (ADR 0040) may do so for hours: its chat is checked this often. */
export const WAITING_CHAT_CHECK_MS = 60_000;
const leftChats = new Set<string>();
/** When each of them was last checked. */
const leftChatCheckedAt = new Map<string, number>();
let leftChatsTimer: ReturnType<typeof setInterval> | undefined;
/** What replies there waited for (ADR 0040), when their runs ended unheard: until the chat's messages load again. */
const leftChatWaits = new Map<string, UnheardWait[]>();

function rememberWaits(threadId: string, listed: ApiThreadRuns["runs"]) {
  const waits = unheardWaits(state, threadId, listed);
  if (waits.length > 0) leftChatWaits.set(threadId, [...(leftChatWaits.get(threadId) ?? []), ...waits]);
}

/** A run that moves on by itself (not one waiting for a person's decision or check). */
const movesOnItsOwn = (run: ActiveRun) => run.status !== "waiting_approval" && run.status !== "needs_attention";

const isWaitingRun = (run: ActiveRun) => run.status === "waiting_desktop" && waitOf(run.localTurn) !== undefined;

/** A bot is busy with it now, or about to be: not one that waits, for a person, a limit or its teammates. */
const isAtWork = (run: ActiveRun) => run.status !== "waiting_handoff" && movesOnItsOwn(run) && !isWaitingRun(run);
quietDependsOn({ workerSleeps: () => state.workerSleeps, isWorkGoingOn: () => state.runs.some(isAtWork) });

/** Whether it's time to look at a chat you left again: a while after the last look when all its runs only wait. */
function isCheckDue(threadId: string) {
  const runs = state.runs.filter((r) => r.threadId === threadId && movesOnItsOwn(r));
  return !runs.every(isWaitingRun) || Date.now() - (leftChatCheckedAt.get(threadId) ?? 0) >= WAITING_CHAT_CHECK_MS;
}

/** Check this chat until its runs end, if a bot is still replying there and nothing follows it. */
function checkWhileAway(threadId: string) {
  if (chatStreams.has(threadId) || !state.runs.some((r) => r.threadId === threadId && movesOnItsOwn(r))) return;
  leftChats.add(threadId);
  leftChatsTimer ??= setInterval(() => void checkLeftChats(), LEFT_CHAT_CHECK_MS);
}

function stopCheckingLeftChats() {
  clearInterval(leftChatsTimer);
  leftChatsTimer = undefined;
}

function stopCheckingWhileAway(threadId: string) {
  leftChats.delete(threadId);
  leftChatCheckedAt.delete(threadId);
  if (leftChats.size === 0) stopCheckingLeftChats();
}

async function checkLeftChats() {
  if (document.visibilityState !== "visible" || isQuiet()) return;
  const orgId = state.org.id;
  let settled = false;
  await Promise.all(
    [...leftChats].filter(isCheckDue).map(async (threadId) => {
      leftChatCheckedAt.set(threadId, Date.now());
      const active = await threadApi.activeRuns(orgId, threadId).catch(() => null);
      // Failed (try again next time), another org by now, or opened again meanwhile (its stream has it).
      if (!active || state.org.id !== orgId || !leftChats.has(threadId)) return;
      rememberWaits(threadId, active.runs);
      set((st) => withRunStatus({ ...st, ...withActiveRuns(st, threadId, active.runs, active.lastEventId, { unfollowed: true }) }));
      if (!state.runs.some((r) => r.threadId === threadId && movesOnItsOwn(r))) {
        stopCheckingWhileAway(threadId);
        settled = true;
      }
    }),
  );
  if (!settled) return;
  void actions.refreshChats(); // the replies' previews and unread counts
  void approvalActions.refreshPendingApprovals({ force: true }); // a run may have stopped to ask
}

/** Tools that add or remove a bot's files: when one finishes, the Files lists on screen catch up. */
const FILE_CHANGING_TOOLS = new Set([
  "files.save", "files.send", "files.edit", "files.delete", "workshop.write", "workshop.run", "workshop.run_at_anthropic", "workshop.run_at_openai", "browser.download", "browser.screenshot",
]);

function onRunEvent(orgId: string, event: ApiRunEvent) {
  if (event.kind === "message_saved" && isBeforeLoaded(event.threadId, event.data.message)) return;
  const unread = event.kind === "message_saved" && isNewFromSomeoneElse(event.threadId, event.data.message);
  set((st) => (st.org.id === orgId ? withRunStatus({ ...st, ...applyRunEvent(st, event) }) : st));
  if (unread) countUnread(event.threadId);
  if (event.kind === "tool_finished" && event.data.status === "succeeded" && FILE_CHANGING_TOOLS.has(event.data.tool)) {
    // Only the lists already loaded (the Files tabs people opened), so nothing loads for nobody.
    for (const folder of Object.keys(state.fileLists)) void actions.loadFiles(folder);
  }
  if (event.kind === "thread_updated" && !event.data.thread.participants.some((p) => p.type === "user" && p.id === state.currentUserId)) {
    // A change that left you out. Heard live, you were removed: the group goes now (the API ends
    // the stream too). Replayed as the chat opened, it's an old change: you may have been added
    // back since, so it stays. Either way the chat list has the last word (and brings the group
    // back if you were added back).
    if (event.id > (replayedUpTo.get(event.threadId) ?? 0)) set((st) => (st.org.id === orgId ? dropThreads(st, new Set([event.threadId])) : st));
    void actions.refreshChats();
  }
  if (event.kind === "run_finished" || event.kind === "run_failed") scheduleUsageRefresh(orgId);
  // Someone asked or decided: the sidebar count may be behind on other chats too.
  if (event.kind === "approval_requested" || event.kind === "approval_decided") void approvalActions.refreshPendingApprovals({ force: true });
  // Heard live only: opening the chat brought its approvals as they are now.
  if (event.kind === "trust_updated" && event.id > (replayedUpTo.get(event.threadId) ?? 0)) void trustChanged(orgId, event.data);
  if (event.kind === "lesson_updated" && event.id > (replayedUpTo.get(event.threadId) ?? 0)) void lessonsChanged(orgId, event.data.botId, event.threadId);
  if (event.kind === "offer_updated" && event.id > (replayedUpTo.get(event.threadId) ?? 0)) void offersChanged(orgId, event.threadId);
}

/* ---------- Unread counts ----------
 * The API counts what you haven't read (`unread` on each chat). The chat you're looking at, on a page
 * in use (`lib/in-use.ts`), is read: opening it, coming back to it and each new message there tell the
 * API. Left open on a desk it isn't: then your phone says when a job is done (ADR 0048). Elsewhere, a new message heard on a stream adds one; `refreshChats` (polled by the shell)
 * brings in the rest, since only open chats have a stream.
 */
let viewedThreadId: string | null = null;

const isLookingAt = (threadId: string) => viewedThreadId === threadId && isInUse();

/** An old reply that went out again (what its bot did was undone, ADR 0051), from before the messages this chat
 *  has loaded: scrolling up brings it, as it is now. */
function isBeforeLoaded(threadId: string, message: ApiMessage) {
  const oldest = state.threadLoads[threadId]?.hasOlder ? state.messages.find((m) => m.threadId === threadId) : undefined;
  return oldest !== undefined && Date.parse(asUtc(message.createdAt)) < Date.parse(oldest.createdAt);
}

/** A saved message we haven't counted yet (a replay or your own doesn't count). A streamed reply is
 *  already in the store while it's written, so only a saved copy means it was seen before. While a
 *  chat loads, its stream replays messages the page is about to bring, so nothing counts then. */
function isNewFromSomeoneElse(threadId: string, message: ApiMessage) {
  if (state.threadLoads[threadId]?.status === "loading") return false;
  const mine = message.author.type === "user" && message.author.id === state.currentUserId;
  return !mine && !state.messages.some((m) => m.id === message.id && m.status !== "streaming");
}

function countUnread(threadId: string) {
  if (isLookingAt(threadId)) return actions.markRead(threadId);
  set((st) => ({ ...st, threads: st.threads.map((t) => (t.id === threadId ? { ...t, unread: t.unread + 1 } : t)) }));
}

/** NEEDS_ATTENTION marks the "error" status this file set, so it can be cleared again. */
const NEEDS_ATTENTION = "Needs attention";

/**
 * A bot's status follows its run: working while it replies, waiting while a decision is
 * pending, needs attention when a person must check; back to idle when it's done.
 */
function withRunStatus(st: State): State {
  let changed = false;
  const bots = st.bots.map((bot) => {
    const runs = st.runs.filter((r) => r.botId === bot.id);
    const next = runStatus(runs, st);
    if (next && (bot.status !== next.status || bot.statusText !== next.statusText)) {
      changed = true;
      return { ...bot, ...next };
    }
    const setByRuns =
      bot.status === "working" || bot.status === "waiting-approval" || bot.statusText === NEEDS_ATTENTION ||
      (bot.status === "sleeping" && bot.statusText?.startsWith(WAITING_FOR));
    if (!next && setByRuns) {
      changed = true;
      return { ...bot, status: "idle" as const, statusText: undefined };
    }
    return bot;
  });
  return changed ? { ...st, bots } : st;
}

/**
 * The most urgent of a bot's runs decides how it shows. A bot that only waits for a limit or a
 * computer (ADR 0040) isn't working and nothing is wrong: it rests, with the grey light, and says
 * what it waits for. One that needs your answer shows it like any approval.
 */
function runStatus(all: ActiveRun[], st: State): Pick<Bot, "status" | "statusText"> | undefined {
  // Messages waiting behind a run say nothing about what the bot does now.
  const runs = all.some((r) => !r.queued) ? all.filter((r) => !r.queued) : all;
  const waitsFor = (r: ActiveRun) => (r.status === "waiting_desktop" ? waitOf(r.localTurn) : undefined);
  if (runs.some((r) => r.status === "needs_attention")) return { status: "error", statusText: NEEDS_ATTENTION };
  if (runs.some((r) => r.status === "waiting_approval" || waitsFor(r) === "approval")) return { status: "waiting-approval", statusText: "Waiting for approval" };
  if (runs.some((r) => waitsFor(r) === "ask")) return { status: "waiting-approval", statusText: "Asks if it may carry on" };
  if (runs.some((r) => waitsFor(r) === "call")) return { status: "working", statusText: "Doing what was approved" };
  const running = runs.find((r) => r.status !== "waiting_handoff" && !waitsFor(r));
  if (running?.status === "waiting_desktop") return { status: "working", statusText: localTurnStatus(running.localTurn) };
  if (running) return { status: "working", statusText: running.messageId ? "Replying…" : "Thinking…" };
  if (runs.some((r) => r.status === "waiting_handoff" || waitsFor(r) === "teammate")) return { status: "working", statusText: WAITING_ON_TEAMMATES };
  return runs.length > 0 ? { status: "sleeping", statusText: waitingStatus(runs[0], st) } : undefined;
}

const WAITING_ON_TEAMMATES = "Waiting on teammates";

/** Marks the "sleeping" status this file set for a wait, so it can be cleared again. */
const WAITING_FOR = "Waiting for ";

/** "Waiting for your Claude limit". No time in it: this line is kept as it is, and "tomorrow" would go stale. */
function waitingStatus(run: ActiveRun, st: State): string {
  const turn = run.localTurn!;
  return WAITING_FOR + waitedThing(notedWait(turn) ?? "offline", turn, requesterOf(st, { ...run, requesterId: turn.requesterId }));
}

/** The API's word for it; else whoever wrote the message that started it; else the one person in a DM. */
function requesterOf(st: State, of: { threadId: string; requesterId?: string; triggerMessageId?: string }): Requester {
  const asked = st.messages.find((m) => m.id === of.triggerMessageId)?.author;
  const dm = st.threads.find((t) => t.id === of.threadId && t.kind === "dm");
  const userId = of.requesterId ?? (asked?.type === "user" ? asked.id : dm?.participants.find((p) => p.type === "user")?.id);
  if (userId !== undefined && userId === st.currentUserId) return { isYou: true };
  const name = firstName(st.users.find((u) => u.id === userId)?.name ?? "");
  return { isYou: false, ...(name ? { name } : {}) };
}

/** A bot working through a local agent: "Waiting for Ali's PC", then "Working in Claude Code". */
function localTurnStatus(turn?: LocalTurn): string {
  if (!turn) return "Working on a computer";
  return turn.state === "queued" ? `Waiting for ${turn.desktopName}` : `Working in ${turn.agentName}`;
}

const setThreadLoad = (threadId: string, load: ThreadLoad) =>
  set((st) => ({ ...st, threadLoads: { ...st.threadLoads, [threadId]: load } }));

/**
 * The newest page of messages, and the chat's approvals so their cards can show (a reply still
 * being written gets a stand-in, see withWaitingApprovals). `active` (null if that list failed)
 * sets this chat's runs. Messages that arrived on the stream meanwhile are kept; when the chat was open
 * all along (`cameBack`), so are the older ones you scrolled up to. Answers whether it worked.
 */
async function loadMessages(orgId: string, threadId: string, active: ApiThreadRuns | null = null, { cameBack = false } = {}): Promise<boolean> {
  const activeRuns = active?.runs ?? null;
  setThreadLoad(threadId, { status: "loading", hasOlder: state.threadLoads[threadId]?.hasOlder ?? false });
  try {
    const [apiPage, apiApprovals] = await Promise.all([
      threadApi.messages(orgId, threadId, { limit: PAGE_SIZE }),
      approvalApi.list(orgId, { status: "all", threadId }).catch(() => []),
    ]);
    if (active && state.org.id === orgId) rememberWaits(threadId, active.runs);
    set((st) => {
      // An update heard on the stream may be newer than the page's cards.
      const updated = Object.values(st.taskChanges).reduce(withTaskChangeIn, apiPage.map(toMessage));
      if (st.org.id !== orgId) return st;
      // What a reply waited for was heard on the stream: kept when the API's page doesn't say it.
      const kept = updated.map((m) => withKnownWait(m, st.messages.find((known) => known.id === m.id)?.waited));
      const page = withUnheardWaits(kept, st.messages, leftChatWaits.get(threadId) ?? []);
      const others = st.messages.filter((m) => m.threadId !== threadId);
      // The page reaches back to a message that's here, so nothing is missing between it and the older ones.
      const reachesBack = cameBack && page.length > 0 && st.messages.some((m) => m.id === page[0].id);
      const isOlder = (m: Message) => reachesBack && Date.parse(m.createdAt) < Date.parse(page[0].createdAt);
      const besidePage = st.messages.filter((m) => m.threadId === threadId && (isOlder(m) || keepBesidePage(st, m, page)));
      const hasOlder = page.length === PAGE_SIZE && (!reachesBack || (st.threadLoads[threadId]?.hasOlder ?? true));
      const loaded = {
        ...st,
        // What only this page knows goes where it happened among the API's page (a failed reply's
        // notice), except a reply still being written: that one is now, so it stays last (the API
        // dates it when it's saved).
        messages: [...others, ...inTimeOrder([...page, ...besidePage.filter((m) => m.status !== "streaming")]), ...besidePage.filter((m) => m.status === "streaming")],
        threadLoads: { ...st.threadLoads, [threadId]: { status: "ready" as const, hasOlder } },
      };
      const withCards = withWaitingApprovals(loaded, apiApprovals.map(toApproval), activeRuns ?? undefined);
      if (!active) return withRunStatus({ ...loaded, ...withCards });
      const withRuns = withActiveRuns(withCards, threadId, active.runs, active.lastEventId);
      // A page that isn't full is the whole chat, so any notice fits in it.
      const since = page.length === PAGE_SIZE ? page[0].createdAt : undefined;
      return withRunStatus({ ...loaded, ...withUnansweredRuns(withRuns, threadId, active.unanswered ?? [], since) });
    });
    shownFromCache.delete(threadId);
    leftChatWaits.delete(threadId);
    cacheMessages(orgId, threadId);
    return true;
  } catch {
    if (state.org.id === orgId) setThreadLoad(threadId, { status: "error", hasOlder: cameBack && (state.threadLoads[threadId]?.hasOlder ?? false) });
    return false;
  }
}

/**
 * This chat's runs as they are now, for a chat that was open but not followed for a while. The list has the
 * last word on what the chat knew: a run that ended, or stopped to ask, isn't told again by the stream. A
 * message sent while it was on its way may not be in it, so then it's asked for again.
 */
async function runsSinceQuiet(orgId: string, threadId: string): Promise<ApiThreadRuns | null> {
  const known = () => state.runs.filter((r) => r.threadId === threadId).map((r) => r.id);
  for (;;) {
    const before = known();
    const active = await threadApi.activeRuns(orgId, threadId).catch(() => null);
    if (!active || state.org.id !== orgId) return active;
    if (known().some((runId) => !before.includes(runId))) continue;
    rememberWaits(threadId, active.runs);
    set((st) => withRunStatus({ ...st, ...withActiveRuns(st, threadId, active.runs, active.lastEventId, { unfollowed: true }) }));
    return active;
  }
}

/* ---------- Messages kept on this device (API only, see message-cache.ts) ----------
 * A chat's newest messages are saved when its page loads and when it closes, and shown at once the
 * next time it opens (after a reload) while the API's page is on its way, which then replaces them.
 */
const cacheKey = (orgId: string, threadId: string) => ({ userId: state.currentUserId, orgId, threadId });

function cacheMessages(orgId: string, threadId: string) {
  if (isDemoMode() || signingOut || state.authStatus !== "signed-in" || state.org.id !== orgId) return;
  void messageCache.save(cacheKey(orgId, threadId), state.messages.filter((m) => m.threadId === threadId));
}

/** Only while the chat's first page is on its way and nothing of it is in the store yet. */
async function showCachedMessages(orgId: string, threadId: string) {
  const cached = await messageCache.read(cacheKey(orgId, threadId));
  const waiting = state.org.id === orgId && state.threadLoads[threadId]?.status === "loading" && !state.messages.some((m) => m.threadId === threadId);
  if (cached.length === 0 || !waiting) return;
  shownFromCache.set(threadId, new Set(cached.map((m) => m.id)));
  set((st) => ({ ...st, messages: [...st.messages, ...cached.map((m) => ({ ...m, threadId }))] }));
}

/** Oldest first. The sort is stable, so messages from the same moment keep the order they had. */
const inTimeOrder = (messages: Message[]) => messages.toSorted((a, b) => Date.parse(a.createdAt) - Date.parse(b.createdAt));

/**
 * A message of this chat already in the store that the newly loaded page doesn't have. Kept: the
 * reply of a run still going (its stand-in, or its streamed words), whatever its time, and
 * anything saved since the page's oldest message (it arrived on the stream after the page was
 * read). Dropped: older ones from an earlier visit, which would leave a gap before the page.
 */
function keepBesidePage(st: State, message: Message, page: Message[]): boolean {
  if (page.some((m) => m.id === message.id)) return false;
  // Shown from this device's cache and not in the API's answer: gone on the server since.
  if (shownFromCache.get(message.threadId)?.has(message.id)) return false;
  if (st.runs.some((r) => message.id === typingId(r.id) || message.id === r.messageId)) return true;
  const oldest = page[0]?.createdAt;
  return oldest === undefined || Date.parse(message.createdAt) >= Date.parse(oldest);
}

/** The older page on its way, per chat, so asking twice loads it once (see `loadOlderMessages`). */
const olderLoads = new Map<string, Promise<ActionResult>>();

async function loadOlderPage(threadId: string): Promise<ActionResult> {
  const oldest = state.messages.find((m) => m.threadId === threadId);
  if (!oldest) return { ok: true };
  const orgId = state.org.id;
  try {
    // Before the oldest message by its time and id: messages written at the same moment aren't skipped.
    const saved = /^[0-9a-f-]{36}$/i.test(oldest.id); // not a message still sending ("local-…")
    const cursor = { limit: PAGE_SIZE, before: oldest.createdAt, beforeId: saved ? oldest.id : undefined };
    const page = (await threadApi.messages(orgId, threadId, cursor)).map(toMessage);
    set((st) => {
      if (st.org.id !== orgId) return st;
      const known = new Set(st.messages.map((m) => m.id));
      const older = page.filter((m) => !known.has(m.id));
      const at = st.messages.findIndex((m) => m.threadId === threadId);
      const messages = at === -1 ? [...st.messages, ...older] : [...st.messages.slice(0, at), ...older, ...st.messages.slice(at)];
      // The status stays as it is: the chat's newest page may be loading again (it reopened meanwhile).
      const status = st.threadLoads[threadId]?.status ?? "ready";
      return { ...st, messages, threadLoads: { ...st.threadLoads, [threadId]: { status, hasOlder: page.length === PAGE_SIZE } } };
    });
    return { ok: true };
  } catch (error) {
    return failure(error);
  }
}

const chatActions = {
  /**
   * Call when a chat is on screen; call what it returns when it leaves. The chat is marked read
   * now, whenever you come back to it, and as messages arrive while you look at it.
   */
  viewThread(threadId: string): () => void {
    viewedThreadId = threadId;
    const readNow = () => {
      if (isLookingAt(threadId)) actions.markRead(threadId);
    };
    noteUse(); // you opened it. In a background tab this does nothing: it isn't read until you look at it.
    readNow();
    const stop = onBackInUse(readNow);
    return () => {
      stop();
      if (viewedThreadId === threadId) viewedThreadId = null;
    };
  },

  /**
   * Your chats again from the API: new counts, previews, groups you were added to or removed from.
   * The list may be a moment old when it lands, so it never undoes what happened meanwhile here:
   * a chat started while it was on its way stays (it's not in the list yet), a chat that left
   * since it was asked for stays gone, a chat read since stays read, and a newer message heard on
   * a stream keeps its preview.
   */
  async refreshChats(): Promise<void> {
    if (isDemoMode() || state.authStatus !== "signed-in") return;
    const orgId = state.org.id;
    const askedAt = tick();
    const known = new Set(state.threads.map((t) => t.id));
    const apiThreads = await threadApi.list(orgId).catch(() => null);
    if (!apiThreads) return;
    set((st) => {
      if (st.org.id !== orgId || st.botsLoading) return st; // the org's first load brings them all
      const goneSince = (id: string) => (removedAt.get(id) ?? 0) > askedAt;
      const listed = apiThreads.filter((t) => !goneSince(t.id)).map((t) => withBotName(toThread(t), st.bots));
      const startedSince = st.threads.filter((t) => !known.has(t.id) && !listed.some((l) => l.id === t.id));
      const threads = listed.map((fresh) => {
        const here = st.threads.find((t) => t.id === fresh.id);
        const newerHere = here !== undefined && Date.parse(here.lastMessageAt) > Date.parse(fresh.lastMessageAt);
        const readSince = isLookingAt(fresh.id) || (readAt.get(fresh.id) ?? 0) > askedAt;
        return {
          ...fresh,
          ...(newerHere ? { lastMessageAt: here.lastMessageAt, lastMessagePreview: here.lastMessagePreview } : {}),
          unread: readSince ? 0 : newerHere ? Math.max(fresh.unread, here.unread) : fresh.unread,
        };
      });
      return { ...st, threads: [...threads, ...startedSince] };
    });
  },

  /** Rename a group. Its creator, owners and admins may (`useCanChangeLead`, the same rule). */
  async renameGroup(threadId: string, title: string): Promise<ActionResult> {
    const name = title.trim();
    if (!name) return { ok: false, error: "Give the group a name." };
    if (isDemoMode()) return putGroup(threadId, (t) => ({ ...t, title: name }));
    return saveGroup(() => threadApi.rename(state.org.id, threadId, name));
  },

  /** Add people and bots to a group. Ones already in it are left as they are. */
  async addToGroup(threadId: string, add: { userIds: string[]; botIds: string[] }): Promise<ActionResult> {
    if (isDemoMode()) {
      return putGroup(threadId, (t) => {
        const added = [...add.userIds.map((id) => ({ type: "user" as const, id })), ...add.botIds.map((id) => ({ type: "bot" as const, id }))];
        const fresh = added.filter((p) => !t.participants.some((q) => q.type === p.type && q.id === p.id));
        return { ...t, participants: [...t.participants, ...fresh] };
      });
    }
    return saveGroup(() => threadApi.addParticipants(state.org.id, threadId, add));
  },

  /**
   * Take a person or a bot out of a group. Removing the lead bot leaves it without a lead.
   * Taking yourself out is leaving (`leaveGroup`): the group leaves your list.
   */
  async removeFromGroup(threadId: string, who: Participant): Promise<ActionResult> {
    if (isDemoMode()) {
      if (who.type === "user" && who.id === state.currentUserId) {
        set((st) => dropThreads(st, new Set([threadId])));
        return { ok: true };
      }
      return putGroup(threadId, (t) => ({
        ...t,
        participants: t.participants.filter((p) => !(p.type === who.type && p.id === who.id)),
        leadBotId: who.type === "bot" && t.leadBotId === who.id ? undefined : t.leadBotId,
      }));
    }
    return saveGroup(() => threadApi.removeParticipant(state.org.id, threadId, who.type, who.id));
  },

  /** Leave a group (anyone in it may). It leaves your list; one you were the last person in is deleted. */
  leaveGroup(threadId: string): Promise<ActionResult> {
    return actions.removeFromGroup(threadId, { type: "user", id: state.currentUserId });
  },
  /**
   * Call when a chat opens; call what it returns when it closes. On the API this loads the
   * chat's messages and follows its live updates. On a server that sleeps it stops while nobody is
   * there (`lib/quiet.ts`), and then catches up as if it opened again. The mock has everything already.
   */
  openThread(threadId: string): () => void {
    void followUpActions.loadFollowUps(threadId);
    if (isDemoMode()) startWaitingDemo(threadId);
    if (isDemoMode() || !state.threads.some((t) => t.id === threadId)) return () => {};
    const orgId = state.org.id;
    stopCheckingWhileAway(threadId); // its stream has it again
    const firstTime = !state.messages.some((m) => m.threadId === threadId);
    setThreadLoad(threadId, { status: "loading", hasOlder: state.threadLoads[threadId]?.hasOlder ?? false });
    // Opened for the first time since the page loaded: what this device kept, until the API answers.
    if (firstTime) void showCachedMessages(orgId, threadId);
    let closed = false;
    let stopFollowing: (() => void) | null = null;
    let isCatchingUp = false;
    let hasLoaded = false;
    let isBehind = false; // something may be missing: catch up again soon
    const load = async (cameBack: boolean) => {
      // The chat's runs first. The stream starts at their `replayFrom`, just before the running
      // runs' first events, so it replays a reply's words and tool lines so far; the messages are
      // read after that, so nothing that happens in between is missed. If the list fails, the
      // stream starts from now, as a best effort.
      const active = cameBack ? await runsSinceQuiet(orgId, threadId) : await threadApi.activeRuns(orgId, threadId).catch(() => null);
      if (closed || state.org.id !== orgId) return;
      replayedUpTo.set(threadId, active?.lastEventId ?? 0); // without the list, the stream starts from now
      stopFollowing = followChat(orgId, threadId, active?.replayFrom);
      if (cameBack) stopCheckingWhileAway(threadId); // a message sent before the stream was back
      const isLoaded = await loadMessages(orgId, threadId, active, { cameBack: hasLoaded });
      hasLoaded ||= isLoaded;
      isBehind = cameBack && !(active && isLoaded);
    };
    const catchUp = async () => {
      if (closed || isCatchingUp || state.org.id !== orgId) return;
      isCatchingUp = true;
      stopFollowing?.();
      stopFollowing = null;
      void followUpActions.loadFollowUps(threadId);
      if (state.lessonsLoaded.has(threadId)) void fetchChatLessons(orgId, threadId); // answered on another device
      if (state.offersLoaded.has(threadId)) void offersChanged(orgId, threadId);
      await load(true).finally(() => (isCatchingUp = false));
    };
    const opening = load(false);
    const again = () => void opening.then(catchUp);
    openChats.set(threadId, again);
    const check = setInterval(() => {
      if (isQuiet()) {
        stopFollowing?.();
        stopFollowing = null;
      } else if (isBehind) void catchUp();
    }, FOLLOW_CHECK_MS);
    const stopHearing = onStirred(() => void opening.then(() => (stopFollowing ? undefined : catchUp())));
    return () => {
      closed = true;
      clearInterval(check);
      stopHearing();
      if (openChats.get(threadId) === again) openChats.delete(threadId);
      stopFollowing?.();
      // A bot still replying here: its reply still lands while you're elsewhere.
      if (state.org.id === orgId) checkWhileAway(threadId);
      // With what arrived while it was open, for next time.
      if (state.threadLoads[threadId]?.status === "ready") cacheMessages(orgId, threadId);
    };
  },

  /**
   * The page of messages before the oldest one shown. API only. One page at a time per chat: asked
   * again while one is on its way (scrolling up and the button), it answers when that one does.
   * Nothing while the chat's newest page is still loading, since the oldest message may change.
   */
  loadOlderMessages(threadId: string): Promise<ActionResult> {
    const pending = olderLoads.get(threadId);
    if (pending) return pending;
    if (isDemoMode() || state.threadLoads[threadId]?.status === "loading") return Promise.resolve({ ok: true });
    const load = loadOlderPage(threadId).finally(() => olderLoads.delete(threadId));
    olderLoads.set(threadId, load);
    return load;
  },

  /** Stop the bot replies in progress in this chat. In the demo, only the Chief demo and work on Ali's PC can be stopped. */
  async stopReplies(threadId: string): Promise<ActionResult> {
    const runs = state.runs.filter((r) => r.threadId === threadId);
    if (isDemoMode()) {
      dropMockQueued(threadId);
      runs.forEach((r) => stopMockRun(r.id));
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      await Promise.all(runs.map((r) => runApi.cancel(orgId, r.id)));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Stop one run, say one that needs attention. Its waiting approvals expire. API only. */
  async stopRun(runId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      stopMockRun(runId);
      return { ok: true };
    }
    try {
      await runApi.cancel(state.org.id, runId);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /**
   * Use another model, for work that waits for a plan's limit or a computer (ADR 0040): another local
   * agent, or a connected provider's model, takes it over for this task. The stream says how it goes on.
   */
  async switchLocalTurn(runId: string, modelId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      switchMockTurn(runId, modelId);
      return { ok: true };
    }
    try {
      await runApi.switchLocalTurn(state.org.id, runId, modelId);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Carry on: work that met a plan's limit again and again may take the next window too (ADR 0040). The stream says when. */
  async carryOnLocalTurn(runId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      const turn = state.runs.find((r) => r.id === runId)?.localTurn;
      if (turn) moveMockTurn(runId, { ...turn, waitingReason: "limit" });
      return { ok: true };
    }
    try {
      await runApi.carryOnLocalTurn(state.org.id, runId);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /**
   * Answer a run that needs attention: the call it stopped on was done, or wasn't. The bot then
   * carries on (it shows as working at once; the stream follows) and never repeats the call by
   * itself. In the mock it's over at once.
   */
  /**
   * Continue, on a reply that stopped at its limit. On the API its run goes on from where it stopped,
   * every step it took still in mind, and the reply streams on. When the API can't (the chat moved on, or
   * the reply came from before a reload), or in the demo: `text` is sent, and a fresh run reads the chat.
   */
  async continueStopped(message: Message, text: string): Promise<ActionResult> {
    const runId = message.stoppedRunId;
    const sendInstead = async (): Promise<ActionResult> => {
      await actions.sendMessage(message.threadId, text);
      return { ok: true };
    };
    if (isDemoMode() || !runId) return sendInstead();
    try {
      await runApi.continue(state.org.id, runId);
    } catch (error) {
      // The chat moved on, or it was a task whose parent went on: a message carries on instead.
      if (error instanceof ApiError && error.code === "send_instead") return sendInstead();
      return failure(error);
    }
    set((st) => withRunStatus({ ...st, ...continueStoppedRun(st, message, runId) }));
    return { ok: true };
  },

  /**
   * Try again, on a reply that failed or was stopped: the bot answers the same message. On the API its run
   * goes on from its last saved step (or starts over, unless that would do something twice: then it says what
   * was done), and the message isn't sent twice. When the chat has moved on, or in the demo, the message is
   * sent again. A message of yours that wasn't sent is sent now.
   */
  async tryAgain(message: Message): Promise<ActionResult> {
    const mine = message.author.type === "user";
    const runId = message.stoppedRunId;
    if (mine || isDemoMode()) return askAgain(message);
    if (!runId) return { ok: false, error: ASK_IN_CHAT };
    const orgId = state.org.id;
    try {
      const run = await runApi.retry(orgId, runId);
      set((st) => (st.org.id === orgId ? withRunStatus({ ...st, ...retryReply(st, message, run.id) }) : st));
      return { ok: true };
    } catch (error) {
      if (error instanceof ApiError && error.code === "send_instead") return askTheSameAgain(orgId, runId, message);
      return failure(error);
    }
  },

  /** Whether the server has no worker running, so replies can't start. False when it can't tell. API only. */
  async areBotsPaused(): Promise<boolean> {
    if (isDemoMode()) return false;
    return healthApi.workerStopped().catch(() => false);
  },

  /** Send now, for your message waiting its turn: the bot working in the chat reads it at its next step. API only. */
  async sendQueuedNow(runId: string): Promise<ActionResult> {
    try {
      await runApi.sendNow(state.org.id, runId);
      set((st) => ({ ...st, runs: st.runs.map((r) => (r.id === runId && r.queued ? { ...r, sendingNow: true } : r)) }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  async resolveRun(runId: string, outcome: "done" | "not_done"): Promise<ActionResult> {
    if (isDemoMode()) {
      setMockRun(null, runId);
      return { ok: true };
    }
    try {
      await runApi.resolve(state.org.id, runId, outcome);
      set((st) =>
        withRunStatus({
          ...st,
          runs: st.runs.map((r) => (r.id === runId && r.status === "needs_attention" ? { ...r, status: "running", error: undefined } : r)),
        }),
      );
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /**
   * Starts a group chat with you plus the bots and people you pick, and returns its id so
   * the screen can open it. A group needs at least one bot: they're who does the work.
   */
  async createGroup(input: NewGroupInput): Promise<ActionResult & { threadId?: string }> {
    const title = input.title.trim();
    if (!title) return { ok: false, error: "Give the group a name." };
    if (input.botIds.length === 0) return { ok: false, error: "Pick at least one bot." };
    const userIds = input.userIds.filter((u) => u !== state.currentUserId);
    const leadBotId = input.leadBotId && input.botIds.includes(input.leadBotId) ? input.leadBotId : input.botIds[0];

    let thread: Thread;
    if (isDemoMode()) {
      thread = {
        id: `t_${id()}`, kind: "group", title, leadBotId, createdBy: state.currentUserId,
        participants: [
          { type: "user", id: state.currentUserId },
          ...userIds.map((u) => ({ type: "user" as const, id: u })),
          ...input.botIds.map((b) => ({ type: "bot" as const, id: b })),
        ],
        lastMessageAt: now(), lastMessagePreview: "", unread: 0,
      };
    } else {
      try {
        thread = toThread(await threadApi.createGroup(state.org.id, { title, botIds: input.botIds, userIds, leadBotId }));
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({ ...st, threads: [thread, ...st.threads.filter((t) => t.id !== thread.id)] }));
    return { ok: true, threadId: thread.id };
  },

  /**
   * Changes a group's lead (the bot that answers messages that @mention no bot), or clears it
   * with null. The group's creator, owners and admins may (`useCanChangeLead`).
   */
  async setGroupLead(threadId: string, botId: string | null): Promise<ActionResult> {
    const orgId = state.org.id;
    const putLead = (leadBotId: string | undefined) =>
      set((st) => ({
        ...st,
        threads: st.threads.map((t) => (t.id === threadId ? { ...t, leadBotId } : t)),
      }));
    if (isDemoMode()) {
      putLead(botId ?? undefined);
      return { ok: true };
    }
    try {
      const saved = toThread(await threadApi.setLead(orgId, threadId, botId));
      if (state.org.id === orgId) putLead(saved.leadBotId);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },
};

/** MOCK: change a group in the store. */
function putGroup(threadId: string, change: (thread: Thread) => Thread): ActionResult {
  set((st) => ({ ...st, threads: st.threads.map((t) => (t.id === threadId ? change(t) : t)) }));
  return { ok: true };
}

/** Save a change to a group on the API, and show the group as it answers (your unread count stays). */
async function saveGroup(save: () => Promise<ApiThread>): Promise<ActionResult> {
  const orgId = state.org.id;
  try {
    const saved = toThread(await save());
    const stillIn = saved.participants.some((p) => p.type === "user" && p.id === state.currentUserId);
    set((st) => {
      if (st.org.id !== orgId) return st;
      if (!stillIn) return dropThreads(st, new Set([saved.id]));
      return { ...st, threads: st.threads.map((t) => (t.id === saved.id ? { ...saved, unread: t.unread, pinned: t.pinned } : t)) };
    });
    return { ok: true };
  } catch (error) {
    return failure(error);
  }
}

/**
 * Shows your message at once, then sends it. The API answers with the saved message and the
 * runs it started; the replies themselves arrive on the chat's event stream.
 */
async function sendApiMessage(threadId: string, text: string, mentions: Participant[], attachments: BotFile[], delivery?: Delivery) {
  stir(); // its answer comes on the stream
  const orgId = state.org.id;
  const local: Message = {
    id: `local-${id()}`, threadId, author: { type: "user", id: state.currentUserId },
    parts: messageParts(text, attachments), createdAt: now(), mentions,
  };
  set((st) => ({ ...st, messages: [...st.messages, local], threads: withPreview(st.threads, local) }));

  try {
    const sent = await threadApi.send(orgId, threadId, text, attachments.map((f) => f.id), delivery);
    const saved = { ...toMessage(sent), mentions };
    set((st) => {
      if (st.org.id !== orgId) return st;
      // The stream may have delivered the saved message first; then just drop the local copy.
      const arrived = st.messages.some((m) => m.id === saved.id);
      const messages = arrived ? st.messages.filter((m) => m.id !== local.id) : st.messages.map((m) => (m.id === local.id ? saved : m));
      // Each waits its turn until its reply starts (`run_started`).
      const newRuns = sent.runIds
        .filter((runId) => !st.runs.some((r) => r.id === runId))
        .map((runId): ActiveRun => ({ id: runId, threadId, triggerMessageId: saved.id, queued: true }));
      return { ...st, messages, runs: [...st.runs, ...newRuns] };
    });
    // Sent, then off to another chat before the API answered: the reply still lands.
    if (state.org.id === orgId) checkWhileAway(threadId);
  } catch (error) {
    const reason = failure(error).error;
    const isUnsure = error instanceof ApiError && error.code === DATABASE_UNAVAILABLE; // it may have been saved before that
    set((st) => ({
      ...st,
      messages: st.messages.map((m) => (m.id === local.id ? { ...m, status: "error" as const, error: isUnsure ? reason : `Not sent. ${reason}` } : m)),
    }));
  }
}

const ASK_IN_CHAT = "Ask again in the chat: what this was answering can't be sent again from here.";

/** The chat moved on, so exactly the message this run was answering is sent once more: only when you wrote it
 *  yourself (not a routine, another bot or someone else), and it's here to be sent. */
async function askTheSameAgain(orgId: string, runId: string, failed: Message): Promise<ActionResult> {
  try {
    const { triggerMessageId } = await runApi.get(orgId, runId);
    const asked = state.messages.find((m) => m.id === triggerMessageId);
    const mine = asked?.author.type === "user" && asked.author.id === state.currentUserId;
    return mine ? askAgain(failed, asked) : { ok: false, error: ASK_IN_CHAT };
  } catch (error) {
    return failure(error);
  }
}

/** Sends a message once more, in place of what failed: `asked`, or your own that wasn't sent, or (in the demo) the last one before the reply. */
function askAgain(failed: Message, asked = failed.author.type === "user" ? failed : lastAskedBefore(failed)): ActionResult {
  const text = asked?.parts.flatMap((p) => (p.type === "text" ? [p.text] : [])).join("\n") ?? "";
  const files = asked?.parts.flatMap((p) => (p.type === "file" ? [toAttachment(p)] : [])) ?? [];
  if (!text && files.length === 0) return { ok: false, error: "The message it was answering isn't here any more. Send it again." };
  set((st) => ({ ...st, messages: st.messages.filter((m) => m.id !== failed.id) }));
  actions.sendMessage(failed.threadId, text, files);
  return { ok: true };
}

function lastAskedBefore(reply: Message): Message | undefined {
  const chat = state.messages.filter((m) => m.threadId === reply.threadId);
  return chat.slice(0, chat.findIndex((m) => m.id === reply.id)).findLast((m) => m.author.type === "user");
}

/** A file in a sent message, as something to attach again (sending needs only its id and what the chat shows). */
const toAttachment = ({ fileId, botId, path, contentType, sizeBytes }: FilePart): BotFile => ({
  id: fileId, botId, path, folder: "", contentType, sizeBytes, available: true, createdAt: now(), updatedAt: now(), url: "",
});

/** What you send: the text (if any), then each attached file, the way the API saves it. */
function messageParts(text: string, attachments: BotFile[]): MessagePart[] {
  const command = parseSlashCommand(text, state.slashCommands);
  return [
    ...(text ? [{ type: "text" as const, text }] : []),
    ...(command && command.command.kind !== "app" ? [{ type: "slash-command" as const, name: command.command.name, args: command.args }] : []),
    ...attachments.map((f): FilePart => ({
      type: "file", fileId: f.id, ...(f.botId ? { botId: f.botId } : {}), path: f.path, contentType: f.contentType, sizeBytes: f.sizeBytes,
    })),
  ];
}

/* ---------- Approvals ----------
 * On the API, cards in a chat come from its event stream; the Approvals page and the sidebar
 * count come from the list, which the shell polls (there's no org-wide stream yet).
 * In the mock, deciding updates the card and the bot confirms in its chat.
 */
const approvalActions = {
  /**
   * Approve or deny. Approving with `editedArgs` runs the action with your changes ("edited").
   * If someone else decided first (409), the card is refreshed to show what happened.
   * `note`, with a denial: what was wrong, which the bot reads and the next card remembers.
   */
  async decideApproval(
    approvalId: string, decision: "approve" | "deny", editedArgs?: Record<string, unknown>, remember?: RememberRule, note?: string,
  ): Promise<DecideResult> {
    if (isDemoMode()) {
      decideMockApproval(approvalId, decision, editedArgs, note);
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      const decided = await approvalApi.decide(orgId, approvalId, {
        decision, ...(editedArgs ? { editedArgs } : {}), ...(remember ? { remember } : {}), ...(note ? { note } : {}),
      });
      putApprovals(orgId, [toApproval(decided)]);
      if (state.botTrust[decided.botId]) void approvalActions.loadBotTrust(decided.botId); // its record just changed
      return { ok: true };
    } catch (error) {
      const { error: message } = failure(error);
      const status = error instanceof ApiError ? error.status : 0;
      // A 409 is also "this tool isn't available any more", while the approval still waits:
      // only a decision we can see counts as a conflict.
      const latest = status === 409 || status === 404 ? await approvalApi.get(orgId, approvalId).catch(() => null) : null;
      if (latest) putApprovals(orgId, [toApproval(latest)]);
      const decided = latest !== null && latest.status !== "pending";
      const reason = status === 400 ? "invalid" : decided ? "conflict" : undefined;
      return { ok: false, error: message, ...(reason ? { reason } : {}), ...(latest ? { status: latest.status } : {}) };
    }
  },

  /** One approval by itself: what a notification opens. `status`: as it is now, decided or not. */
  async loadApproval(approvalId: string): Promise<{ ok: true; status: ApprovalStatus } | { ok: false; error: string; notFound: boolean }> {
    if (isDemoMode()) {
      const found = state.approvals.find((a) => a.id === approvalId);
      return found ? { ok: true, status: found.status } : { ok: false, error: "There's no such request.", notFound: true };
    }
    const orgId = state.org.id;
    try {
      const approval = toApproval(await approvalApi.get(orgId, approvalId));
      putApprovals(orgId, [approval]);
      return { ok: true, status: approval.status };
    } catch (error) {
      // 422: the address has something that isn't an approval's id.
      const notFound = error instanceof ApiError && (error.status === 404 || error.status === 422);
      return { ...failure(error), notFound };
    }
  },

  /**
   * For the Approvals page: every approval waiting in your chats, and the newest page of all of
   * them (the Decided tab pages back from there with `loadMoreApprovals`). API only.
   */
  async loadApprovals(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: true };
    const orgId = state.org.id;
    const waiting = approvalApi.list(orgId, { status: "pending" }).then((pending): ActionResult => {
      putApprovals(orgId, pending.map(toApproval));
      return { ok: true };
    }, failure);
    const [pending, history] = await Promise.all([waiting, loadApprovalPage(orgId, undefined, { first: true })]);
    return pending.ok ? history : pending;
  },

  /**
   * The next page of the Approvals page's history (one bot's, with `botId`): the first, if that
   * history hasn't started yet. Asked again while a page is on its way, or once there's no more,
   * it does nothing. API only.
   */
  loadMoreApprovals(botId?: string): Promise<ActionResult> {
    const history = state.approvalHistory[botId ?? ALL_APPROVALS];
    if (isDemoMode() || history?.loading || history?.hasMore === false) return Promise.resolve({ ok: true });
    return loadApprovalPage(state.org.id, botId, { first: history === undefined });
  },

  /**
   * What's waiting now, for the sidebar count. One we thought was waiting but isn't in the list
   * any more was decided somewhere we weren't watching, so it's fetched again. API only.
   */
  async refreshPendingApprovals({ force = false }: { force?: boolean } = {}): Promise<void> {
    if (isDemoMode() || state.authStatus !== "signed-in") return;
    const orgId = state.org.id;
    // The poll, a chat's events and React's dev double effects ask at once: one request serves them.
    if (force) forgetLoad(`approvals:${orgId}`);
    return loadOnce(`approvals:${orgId}`, 2_000, () => fetchPendingApprovals(orgId));
  },

  /** A bot's record (ADR 0041), for its details: what it does by itself, what it's earning, what it asks you. */
  async loadBotTrust(botId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      setBotTrust(orgId, botId, { loading: false, record: demoTrust(botId) });
      return { ok: true };
    }
    setBotTrust(orgId, botId, { loading: true, record: state.botTrust[botId]?.record });
    try {
      setBotTrust(orgId, botId, { loading: false, record: toBotTrust(await approvalApi.trust(orgId, botId)) });
      return { ok: true };
    } catch (error) {
      const result = failure(error);
      setBotTrust(orgId, botId, { loading: false, record: state.botTrust[botId]?.record, error: result.error });
      return result;
    }
  },

  /**
   * Answer what a bot asks ("yes" saves an approval rule), give back what it lost ("yes"), or let go of
   * a "never" ("not-yet"). Someone may have answered first, or one of these was denied meanwhile: then it
   * says so, and the card and the bot's record show what's true now.
   */
  async answerPromotion(botId: string, promotionId: string, answer: PromotionAnswer): Promise<ActionResult> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      answerMockPromotion(botId, promotionId, answer);
      return { ok: true };
    }
    const card = state.approvals.find((a) => a.promotion?.id === promotionId);
    try {
      setBotTrust(orgId, botId, { loading: false, record: toBotTrust(await approvalApi.answerPromotion(orgId, botId, promotionId, answer)) });
    } catch (error) {
      void trustChanged(orgId, { botId, approvalId: card?.id ?? null });
      return failure(error);
    }
    if (card) await refetchApproval(orgId, card.id);
    return { ok: true };
  },

  /**
   * Have the bot ask again: its approval rule goes, from its next step. Owners, admins and whoever saved
   * it may; one someone else removed first is gone here too.
   */
  async removeApprovalRule(botId: string, ruleId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      const record = demoTrust(botId);
      setBotTrust(orgId, botId, { loading: false, record: { ...record, ...mockTrust.afterAskAgain(record, botId, ruleId, demoMe(), now()) } });
      return { ok: true };
    }
    try {
      await approvalApi.removeRule(orgId, botId, ruleId);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) return failure(error);
    }
    await approvalActions.loadBotTrust(botId);
    return { ok: true };
  },
};

/* ---------- While you were away ----------
 * Home's report of what your bots did since you were last here. The API works it out from the
 * records of their runs; this only shows it, and says when you've seen it.
 */
const awayActions = {
  /** Load the report. Asked for again when you come back to the tab; `force` after something it lists changed. */
  loadAway({ force = false }: { force?: boolean } = {}): Promise<void> {
    if (isDemoMode() || state.authStatus !== "signed-in" || !state.org.id) return Promise.resolve();
    const orgId = state.org.id;
    if (force) forgetLoad(`away:${orgId}`);
    return loadOnce(`away:${orgId}`, 30_000, async () => {
      const loaded = await awayApi.report(orgId).catch(() => null);
      if (state.org.id !== orgId) return;
      if (!loaded) return set((st) => ({ ...st, away: { ...st.away, status: "error" } }));
      putApprovals(orgId, loaded.approvals.map(toApproval));
      set((st) => ({ ...st, away: { status: "ready", report: toAwayReport(loaded) }, dailyEmail: loaded.dailyEmail }));
    });
  },

  /**
   * You've seen the report: the next one starts where this one was made. It stays for this visit (a
   * reload shows it again), unless you put it away (`done`). A failure is only told when you did that:
   * otherwise the report just shows again next time.
   */
  async markAwaySeen({ done = false }: { done?: boolean } = {}): Promise<ActionResult> {
    const report = state.away.report;
    if (!report) return { ok: true };
    const orgId = state.org.id;
    if (!isDemoMode()) {
      try {
        await awayApi.seen(orgId, report.until, done);
      } catch (error) {
        return failure(error);
      }
    }
    if (done) {
      const counts = { done: 0, answered: 0, failed: 0 };
      set((st) =>
        st.org.id === orgId && st.away.report === report
          ? { ...st, away: { ...st.away, report: { ...report, since: report.until, firstVisit: false, more: false, counts, done: [], failed: [] } } }
          : st,
      );
      forgetLoad(`away:${orgId}`);
    }
    return { ok: true };
  },

  /** Whether this server can email you the report, and when it goes out. The demo sends nothing. */
  async loadDailyEmail(): Promise<ActionResult> {
    if (isDemoMode() || !state.org.id) return { ok: true };
    const orgId = state.org.id;
    try {
      setDailyEmail(orgId, await awayApi.email(orgId));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Switch your daily email on (`minute` of the day in UTC) or off (null). */
  async saveDailyEmail(minute: number | null): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "The demo doesn't send email. Sign up to get yours." };
    const orgId = state.org.id;
    try {
      setDailyEmail(orgId, await awayApi.setEmail(orgId, minute));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** The link in the daily email: stops it, signed in or not. */
  stopDailyEmail: (token: string): Promise<ActionResult> => openEmailLink(() => awayApi.unsubscribe(token)),

  /** The link that shows your address is yours, signed in or not: your daily email may go there. */
  confirmDailyEmail: (token: string): Promise<ActionResult> => openEmailLink(() => awayApi.confirmEmail(token)),
};

/* ---------- Notifications on your phone ----------
 * The server keeps which devices have them on; `lib/push.ts` does the browser's side. A device is
 * tied to its sign-in, so signing out here switches it off. This browser remembers that it was on, to
 * put it right quietly after a new sign-in or when the browser's push address changed.
 */
const PUSH_KEY = "botdesk.push";
/** Signed in on this page, not only found signed in: only then may a device that's no longer listed come back. */
let signedInHere = false;

interface PushHere {
  userId: string;
  endpoint: string;
  publicKey: string;
}

function rememberPushHere(here: PushHere | null) {
  try {
    if (here) localStorage.setItem(PUSH_KEY, JSON.stringify(here));
    else localStorage.removeItem(PUSH_KEY);
  } catch {}
}

function pushHere(): PushHere | null {
  try {
    const saved = JSON.parse(localStorage.getItem(PUSH_KEY) ?? "null") as PushHere | null;
    return saved && saved.userId === state.currentUserId ? saved : null;
  } catch {
    return null;
  }
}

async function forgetPushHere() {
  rememberPushHere(null);
  await unsubscribeHere().catch(() => {});
}

async function subscribeThisDevice(publicKey: string): Promise<PushSettings> {
  const address = await subscribeHere(publicKey);
  const push = await pushApi.switchOn(address, deviceName());
  rememberPushHere({ userId: state.currentUserId, endpoint: address.endpoint, publicKey: push.publicKey });
  return push;
}

const DEMO_PUSH = "The demo doesn't send notifications. Sign up to get yours.";
const NO_ADDRESS = "Your browser couldn't set up notifications. Check your connection and try again. In a private window they don't work.";

const pushActions = {
  async loadPush(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: true };
    try {
      const push = await pushApi.read();
      set((st) => ({ ...st, push }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** On for this device. Call it straight from a click: the browser asks its own question first. */
  async switchOnPush(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: DEMO_PUSH };
    try {
      if (!(await askToNotify())) return { ok: false, error: "Your browser didn't allow notifications, so they stay off." };
      const { publicKey } = await pushApi.read();
      const push = await subscribeThisDevice(publicKey);
      set((st) => ({ ...st, push }));
      return { ok: true };
    } catch (error) {
      return error instanceof ApiError ? failure(error) : { ok: false, error: NO_ADDRESS };
    }
  },

  /** Off for one of your devices, this one or another. */
  async switchOffPush(deviceId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      set((st) => (st.push ? { ...st, push: { ...st.push, devices: st.push.devices.filter((d) => d.id !== deviceId) } } : st));
      return { ok: true };
    }
    if (state.push?.devices.some((d) => d.id === deviceId && d.thisDevice)) await forgetPushHere();
    try {
      await pushApi.switchOff(deviceId);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) return failure(error); // 404: gone already
    }
    return pushActions.loadPush();
  },

  async savePushKinds(kinds: Partial<PushKinds>): Promise<ActionResult> {
    try {
      const saved = isDemoMode() ? null : await pushApi.setKinds(kinds);
      set((st) => ({ ...st, push: saved ?? (st.push && { ...st.push, kinds: { ...st.push.kinds, ...kinds } }) }));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Send a hello to this device. When its push service says it's gone, it isn't on any more. */
  async tryPush(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: DEMO_PUSH };
    try {
      await pushApi.test();
      return { ok: true };
    } catch (error) {
      void pushActions.loadPush();
      return failure(error);
    }
  },

  /**
   * When BotDesk opens: read your notifications, and if they were on here, put right what changed since
   * (a new sign-in, another push address, a new server key). Switched off from another device: off here too.
   */
  async keepPush(): Promise<void> {
    if (isDemoMode() || !(await pushActions.loadPush()).ok) return;
    const [here, push, isNewSignIn] = [pushHere(), state.push, signedInHere];
    signedInHere = false;
    if (!here || !push || !mayNotify()) return;
    const listed = push.devices.some((device) => device.thisDevice);
    const sameKey = here.publicKey === push.publicKey;
    if (!listed && sameKey && !isNewSignIn) return forgetPushHere();
    try {
      if (listed && sameKey && (await addressHere()) === here.endpoint) return;
      const saved = await subscribeThisDevice(push.publicKey);
      set((st) => ({ ...st, push: saved }));
    } catch {
      // The next time BotDesk opens tries again.
    }
  },

  /** You're using BotDesk now, so your phone needn't tell you; or you just looked away. */
  async saveLooking(looking: boolean): Promise<void> {
    if (isDemoMode() || state.authStatus !== "signed-in") return;
    await pushApi.looking(looking).catch(() => {});
  },
};

async function openEmailLink(open: () => Promise<void>): Promise<ActionResult> {
  if (apiBaseUrl() === "") return { ok: false, error: "This link works once botdesk is connected to its API." };
  try {
    await open();
    return { ok: true };
  } catch (error) {
    return failure(error);
  }
}

const DEMO_SLACK = "The demo isn't connected to Slack. Sign up to connect yours.";

/* Slack (ADR 0063): the organization's app (owners and admins), and your own connection to it. */
const slackActions = {
  async loadSlackTeam(): Promise<ActionResult> {
    return isDemoMode() ? { ok: true } : withSlackTeam((orgId) => slackApi.team(orgId));
  },

  /** Asks Slack first: both keys work and nothing is missing, or the answer says what to do. */
  async saveSlackKeys(keys: SlackKeys): Promise<ActionResult> {
    return isDemoMode() ? { ok: false, error: DEMO_SLACK } : withSlackTeam((orgId) => slackApi.saveKeys(orgId, keys));
  },

  async setSlackApprovals(approvals: boolean): Promise<ActionResult> {
    if (!isDemoMode()) return withSlackTeam((orgId) => slackApi.change(orgId, approvals));
    set((st) => (st.slackTeam?.app ? { ...st, slackTeam: { ...st.slackTeam, app: { ...st.slackTeam.app, approvals } } } : st));
    return { ok: true };
  },

  async removeSlack(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: DEMO_SLACK };
    const orgId = state.org.id;
    try {
      await slackApi.remove(orgId);
    } catch (error) {
      return failure(error);
    }
    set((st) => (st.org.id === orgId ? { ...st, mySlack: null, slackTeam: st.slackTeam && { ...st.slackTeam, app: null } } : st));
    return { ok: true };
  },

  async loadMySlack(): Promise<ActionResult> {
    return isDemoMode() ? { ok: true } : withMySlack((orgId) => slackApi.mine(orgId));
  },

  /** A line to send in Slack, for ten minutes. The one before stops working. */
  async newSlackCode(): Promise<SlackCode> {
    if (isDemoMode()) return { ok: false, error: DEMO_SLACK };
    try {
      return { ok: true, ...(await slackApi.newCode(state.org.id)) };
    } catch (error) {
      return failure(error);
    }
  },

  async changeMySlack(change: { firstBotId?: string | null; mayApprove?: boolean }): Promise<ActionResult> {
    if (!isDemoMode()) return withMySlack((orgId) => slackApi.changeMine(orgId, change));
    set((st) => (st.mySlack?.account ? { ...st, mySlack: { ...st.mySlack, account: { ...st.mySlack.account, ...change } } } : st));
    return { ok: true };
  },

  async disconnectSlack(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: DEMO_SLACK };
    try {
      await slackApi.disconnect(state.org.id);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) return failure(error); // 404: gone already
    }
    return slackActions.loadMySlack();
  },
};

async function withSlackTeam(ask: (orgId: string) => Promise<SlackTeam>): Promise<ActionResult> {
  const orgId = state.org.id;
  try {
    const slackTeam = await ask(orgId);
    set((st) => (st.org.id === orgId ? { ...st, slackTeam } : st));
    return { ok: true };
  } catch (error) {
    return failure(error);
  }
}

async function withMySlack(ask: (orgId: string) => Promise<MySlack>): Promise<ActionResult> {
  const orgId = state.org.id;
  try {
    const mySlack = await ask(orgId);
    set((st) => (st.org.id === orgId ? { ...st, mySlack } : st));
    return { ok: true };
  } catch (error) {
    return failure(error);
  }
}

function setDailyEmail(orgId: string, dailyEmail: DailyEmail) {
  set((st) => (st.org.id === orgId ? { ...st, dailyEmail } : st));
}

/** Puts a bot's record in place, unless you switched org meanwhile. */
function setBotTrust(orgId: string, botId: string, load: BotTrustLoad) {
  set((st) => (st.org.id === orgId ? { ...st, botTrust: { ...st.botTrust, [botId]: load } } : st));
}

/** `trust_updated`: the card it's about may ask you something now, and a record that's showing changed. */
async function trustChanged(orgId: string, { botId, approvalId }: { botId: string; approvalId: string | null }) {
  if (state.botTrust[botId]) void approvalActions.loadBotTrust(botId);
  if (approvalId) await refetchApproval(orgId, approvalId);
}

async function refetchApproval(orgId: string, approvalId: string) {
  const latest = await approvalApi.get(orgId, approvalId).catch(() => null);
  if (latest) putApprovals(orgId, [toApproval(latest)]);
}

/** The Approvals page's history comes this many at a time. */
export const APPROVALS_PAGE_SIZE = 30;
const ALL_APPROVALS = "all";

function setApprovalHistory(orgId: string, key: string, history: ApprovalHistory) {
  set((st) => (st.org.id === orgId ? { ...st, approvalHistory: { ...st.approvalHistory, [key]: history } } : st));
}

/** One page of approvals of every status (one bot's, with `botId`), newest first, after the last one loaded. */
async function loadApprovalPage(orgId: string, botId: string | undefined, { first }: { first: boolean }): Promise<ActionResult> {
  const key = botId ?? ALL_APPROVALS;
  const from = first ? undefined : state.approvalHistory[key];
  setApprovalHistory(orgId, key, { hasMore: true, before: from?.before, beforeId: from?.beforeId, loading: true });
  try {
    const page = await approvalApi.list(orgId, { status: "all", botId, limit: APPROVALS_PAGE_SIZE, before: from?.before, beforeId: from?.beforeId });
    putApprovals(orgId, page.map(toApproval));
    const last = page.at(-1);
    setApprovalHistory(orgId, key, {
      hasMore: page.length === APPROVALS_PAGE_SIZE, loading: false, before: last?.requestedAt ?? from?.before, beforeId: last?.id ?? from?.beforeId,
    });
    return { ok: true };
  } catch (error) {
    const result = failure(error);
    setApprovalHistory(orgId, key, { hasMore: true, loading: false, error: result.error, before: from?.before, beforeId: from?.beforeId });
    return result;
  }
}

/** The waiting approvals, and any we thought were waiting that were decided somewhere else. */
async function fetchPendingApprovals(orgId: string): Promise<void> {
  const pending = await approvalApi.list(orgId, { status: "pending" }).catch(() => null);
  if (!pending) return;
  const stillPending = new Set(pending.map((a) => a.id));
  const settled = state.approvals.filter((a) => a.status === "pending" && !stillPending.has(a.id));
  const refetched = await Promise.all(settled.map((a) => approvalApi.get(orgId, a.id).catch(() => null)));
  putApprovals(orgId, [...pending, ...refetched.filter((a) => a !== null)].map(toApproval));
}

/** Adds or updates approvals, unless you switched org meanwhile. */
function putApprovals(orgId: string, approvals: Approval[]) {
  set((st) => (st.org.id === orgId ? { ...st, approvals: approvals.reduce(upsertApproval, st.approvals) } : st));
}

/** MOCK: a demo bot's record: where it stands (what you answered since, or how it starts), and what was decided. */
function demoTrust(botId: string): BotTrust {
  const bot = state.bots.find((b) => b.id === botId);
  const level = strictestLevel(bot?.securityLevel ?? "ask-before-acting", state.org.maxSecurityLevel);
  const start = mockTrust.trust[botId] ?? mockTrust.NEW;
  const { question, kinds } = state.botTrust[botId]?.record ?? start;
  const decided = state.approvals.filter((a) => a.botId === botId && a.status !== "pending");
  return {
    ...(question ? { question } : {}), kinds, level,
    limits: level === "read-only" || level === "full-access" ? [] : ["spend", "destructive", "credential", "websites", "outside"],
    counts: decided.reduce((counts, a) => (a.status === "pending" ? counts : { ...counts, [a.status]: counts[a.status] + 1 }), start.counts),
    latest: [...decided.flatMap(toLatest), ...start.latest].slice(0, 3),
  };
}

function toLatest({ id, threadId, title, summary, status, note, decidedBy, decidedAt }: Approval): LatestDecision[] {
  if (status === "pending") return [];
  const who = state.users.find((u) => u.id === decidedBy);
  return [{ approvalId: id, threadId, title, summary, status, ...(note ? { note } : {}), ...(who ? { by: { id: who.id, name: who.name } } : {}), ...(decidedAt ? { decidedAt } : {}) }];
}

const demoMe = () => ({ id: state.currentUserId, name: state.users.find((u) => u.id === state.currentUserId)?.name ?? "You" });

/** MOCK: your answer, on the bot's record and on the card it was asked under. */
function answerMockPromotion(botId: string, promotionId: string, answer: PromotionAnswer) {
  const before = demoTrust(botId);
  const { record, promotion } = mockTrust.afterAnswer(before, promotionId, answer, demoMe(), now());
  if (!promotion) return;
  setBotTrust(state.org.id, botId, { loading: false, record: { ...before, ...record } });
  set((st) => ({ ...st, approvals: st.approvals.map((a) => (a.promotion?.id === promotionId ? { ...a, promotion } : a)) }));
}

/** MOCK: decide at once; the bot's status follows, and it confirms in the chat. */
function decideMockApproval(approvalId: string, decision: "approve" | "deny", editedArgs?: Record<string, unknown>, note?: string) {
  const before = state.approvals.find((a) => a.id === approvalId);
  if (!before || before.status !== "pending") return;
  const edited = decision === "approve" && editedArgs !== undefined && JSON.stringify(editedArgs) !== JSON.stringify(before.args);
  const status: ApprovalStatus = decision === "deny" ? "denied" : edited ? "edited" : "approved";
  const decidedAt = now();
  set((st) => ({
    ...st,
    approvals: st.approvals.map((a) =>
      a.id === approvalId
        ? {
            ...a, status, decidedBy: st.currentUserId, decidedAt,
            ...(decision === "approve" ? { finalArgs: editedArgs ?? a.args ?? null } : {}),
            ...(edited ? { preview: previewFromArgs(editedArgs) } : {}),
            ...(note ? { note } : {}),
          }
        : a,
    ),
  }));

  // A local agent's question: its turn was parked for the answer, and carries on (ADR 0040).
  const parked = before.runId ? mockDemoRuns.get(before.runId) : undefined;
  if (parked?.carryOn) return later(parked.carryOn, 700);

  // Keep the bot's status honest: how many decisions does it still need from you?
  const stillWaiting = state.approvals.filter((x) => x.botId === before.botId && x.status === "pending").length;
  actions.updateBot(
    before.botId,
    stillWaiting > 0
      ? { status: "waiting-approval", statusText: `${stillWaiting} waiting for you` }
      : { status: "idle", statusText: "All caught up" },
  );

  // MOCK: the bot confirms. Real bots report the actual result of the action.
  const text = decision === "approve" ? `Done: ${before.title}.` : `Okay, I won't go ahead with “${before.title}”.`;
  later(() => pushBotMessage(before.threadId, before.botId, [{ type: "text", text }]), 700);
}

/* ---------- Models & keys ----------
 * Model providers, their keys, and the live list of models bots can pick from
 * (Settings → Models & keys, the bot model picker). On the API a key goes in and never
 * comes back: the store only ever holds its last 4 characters. In the demo a key "works"
 * unless it starts with "bad", so the error path can be tried too.
 */

/**
 * What you type to connect a provider. Custom servers add a name and a base URL; their key may be
 * empty. Editing one, an empty key keeps the saved key unless the base URL changes; `noKey` drops it.
 */
export interface ProviderKeyInput {
  apiKey: string;
  baseUrl?: string;
  label?: string;
  noKey?: boolean;
}

/**
 * The org's providers and every connected provider's models, fetched together. Shared with any
 * other part of the app asking within a few seconds; `refresh` (and a key change) reads again.
 */
function loadModelCatalog(orgId: string, refresh = false): Promise<void> {
  if (refresh) forgetLoad(`models:${orgId}`);
  return loadOnce(`models:${orgId}`, 10_000, () => fetchModelCatalog(orgId, refresh));
}

/** After a key changed: read the catalog again, whatever was read a moment ago. */
function reloadModelCatalog(orgId: string): Promise<void> {
  forgetLoad(`models:${orgId}`);
  return loadModelCatalog(orgId);
}

async function fetchModelCatalog(orgId: string, refresh: boolean) {
  set((st) => ({ ...st, modelsLoading: true }));
  const [providers, list] = await Promise.all([
    modelApi.providers(orgId).catch(() => null),
    modelApi.models(orgId, refresh).catch(() => null),
  ]);
  set((st) => {
    if (st.org.id !== orgId) return st; // switched org while loading
    return {
      ...st,
      // Local agents' provider (ADR 0033) has no key to manage: its models are grouped by the lists themselves.
      modelProviders: providers?.filter((p) => p.id !== LOCAL_PROVIDER).map(toModelProvider) ?? st.modelProviders,
      models: list?.models.map(toModel) ?? st.models,
      defaultModel: list ? (list.default ?? null) : st.defaultModel,
      modelProblems: list ? list.errors : [{ provider: "", message: "Couldn't load the models. Try again in a moment." }],
      modelsLoading: false,
    };
  });
}

function withProvider(providers: ModelProvider[], saved: ModelProvider) {
  return providers.some((p) => p.id === saved.id) ? providers.map((p) => (p.id === saved.id ? saved : p)) : [...providers, saved];
}

/** MOCK: why a key that starts with "bad" is refused, as the API says it. */
const BAD_KEY = "That key didn't work: the provider doesn't accept it. Copy the whole key again, or make a new one.";
const keyHintOf = (key: string) => (key.length >= 12 ? key.slice(-4) : undefined);
const CUSTOM_HINT = "Any OpenAI-compatible server: Ollama, LM Studio, vLLM.";
/** MOCK: what a newly connected provider offers in the demo. */
const MOCK_NEW_MODELS: Record<string, Model[]> = {
  groq: [{ id: "groq:llama-3.3-70b-versatile", provider: "groq", name: "llama-3.3-70b-versatile", contextWindow: 131_072 }],
};

/** MOCK: "checks" the key, then connects the provider (or adds a custom server). */
function saveMockKey(providerId: string, { apiKey, baseUrl, label, noKey }: ProviderKeyInput): ActionResult {
  const key = apiKey.trim();
  if (key.startsWith("bad")) return { ok: false, error: BAD_KEY };
  const existing = state.modelProviders.find((p) => p.id === providerId);
  const isNewCustom = providerId === "custom";
  if (!existing && !isNewCustom) return { ok: false, error: "We don't support that provider." };
  const kind = existing?.kind ?? "custom";
  if (kind !== "custom" && !key) return { ok: false, error: "Paste the API key." };
  const newUrl = baseUrl?.trim().replace(/\/+$/, "") || existing?.baseUrl;
  const keepsKey = kind === "custom" && !key && !noKey && existing?.keyHint !== undefined;
  if (keepsKey && newUrl !== existing?.baseUrl) {
    return { ok: false, error: "You changed the base URL, so paste the API key again (or choose No key). A saved key is never sent to a new address." };
  }
  const hint = keepsKey ? existing?.keyHint : keyHintOf(key);
  const saved: ModelProvider = {
    id: isNewCustom ? `custom-${id()}` : providerId,
    kind,
    name: label?.trim() || existing?.name || "Custom",
    hint: existing?.hint ?? CUSTOM_HINT,
    connected: true, source: "org", status: "ok", lastVerifiedAt: now(),
    keysPage: existing?.keysPage, searchesWeb: existing?.searchesWeb,
    ...(hint ? { keyHint: hint } : {}),
    ...(kind === "custom" ? { baseUrl: newUrl } : {}),
  };
  const added = (MOCK_NEW_MODELS[saved.id] ?? []).filter((m) => !state.models.some((known) => known.id === m.id));
  set((st) => ({ ...st, modelProviders: withProvider(st.modelProviders, saved), models: [...st.models, ...added] }));
  return { ok: true };
}

/** A built-in provider goes back to "Add key"; a custom server goes away. Its models go with it. */
function forgetProviderKey(providerId: string) {
  set((st) => ({
    ...st,
    modelProviders: st.modelProviders.flatMap((p) => {
      if (p.id !== providerId) return [p];
      return p.kind === "custom" ? [] : notConnected([p]);
    }),
    models: st.models.filter((m) => m.provider !== providerId),
  }));
}

const modelActions = {
  /** Fetch providers and models again. `refresh` skips the API's ~10 minute cache. */
  loadModels({ refresh = false }: { refresh?: boolean } = {}): Promise<void> {
    if (isDemoMode()) return Promise.resolve();
    return loadModelCatalog(state.org.id, refresh);
  },

  /** Add or replace a provider's key (owners and admins). The API checks it live first. "custom" adds a server. */
  async saveProviderKey(providerId: string, input: ProviderKeyInput): Promise<ActionResult> {
    if (isDemoMode()) return saveMockKey(providerId, input);
    const orgId = state.org.id;
    try {
      const saved = toModelProvider(await modelApi.saveKey(orgId, providerId, input));
      set((st) => (st.org.id === orgId ? { ...st, modelProviders: withProvider(st.modelProviders, saved) } : st));
    } catch (error) {
      return failure(error);
    }
    void reloadModelCatalog(orgId);
    return { ok: true };
  },

  /** Check a saved key again. `ok: false` carries the provider's reason. */
  async testProviderKey(providerId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      set((st) => ({ ...st, modelProviders: st.modelProviders.map((p) => (p.id === providerId ? { ...p, status: "ok", lastVerifiedAt: now() } : p)) }));
      return { ok: true };
    }
    try {
      const result = await modelApi.testKey(state.org.id, providerId);
      set((st) => ({ ...st, modelProviders: withProvider(st.modelProviders, toModelProvider(result.provider)) }));
      return result.ok ? { ok: true } : { ok: false, error: result.error ?? "That key didn't work." };
    } catch (error) {
      return failure(error);
    }
  },

  /** Remove the org's key. On the API, a key set on the server may still keep the provider connected. */
  async removeProviderKey(providerId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      forgetProviderKey(providerId);
      return { ok: true };
    }
    try {
      await modelApi.removeKey(state.org.id, providerId);
    } catch (error) {
      return failure(error);
    }
    forgetProviderKey(providerId); // at once; the reload below says whether a server key takes over
    void reloadModelCatalog(state.org.id);
    return { ok: true };
  },

  /** My keys in the current org (Settings → Models & keys). The demo starts with none. */
  async loadMyKeys(): Promise<void> {
    const orgId = state.org.id;
    if (isDemoMode()) return; // the demo's are in its seed
    const keys = await modelApi.myKeys(orgId).catch(() => null);
    set((st) => (st.org.id === orgId ? { ...st, myKeys: keys?.map(toModelProvider) ?? st.myKeys ?? [] } : st));
  },

  /** Your own key for a built-in provider (any member). Checked live on the API; once saved, only its last 4 characters come back. */
  async saveMyKey(providerId: string, apiKey: string): Promise<ActionResult> {
    const orgId = state.org.id;
    let saved: ModelProvider;
    if (isDemoMode()) {
      const key = apiKey.trim();
      if (key.startsWith("bad")) return { ok: false, error: BAD_KEY };
      const provider = state.myKeys?.find((p) => p.id === providerId);
      if (!provider) return { ok: false, error: "We don't support that provider." };
      const hint = keyHintOf(key);
      saved = { ...provider, connected: true, source: "member", status: "ok", lastVerifiedAt: now(), ...(hint ? { keyHint: hint } : {}) };
    } else {
      try {
        saved = toModelProvider(await modelApi.saveMyKey(orgId, providerId, apiKey.trim()));
      } catch (error) {
        return failure(error);
      }
      void reloadModelCatalog(orgId); // models only your key reaches show up for you too
    }
    set((st) => (st.org.id === orgId ? { ...st, myKeys: withProvider(st.myKeys ?? [], saved) } : st));
    return { ok: true };
  },

  /** Check your own saved key again, like `testProviderKey` for the org's. `ok: false` carries the provider's reason. */
  async testMyKey(providerId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      set((st) => ({ ...st, myKeys: (st.myKeys ?? []).map((p) => (p.id === providerId ? { ...p, status: "ok", lastVerifiedAt: now() } : p)) }));
      return { ok: true };
    }
    try {
      const result = await modelApi.testMyKey(orgId, providerId);
      set((st) => (st.org.id === orgId ? { ...st, myKeys: withProvider(st.myKeys ?? [], toModelProvider(result.provider)) } : st));
      return result.ok ? { ok: true } : { ok: false, error: result.error ?? "That key didn't work." };
    } catch (error) {
      return failure(error);
    }
  },

  /** Remove your own key. Your runs go back to the org's key, if it has one. */
  async removeMyKey(providerId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (!isDemoMode()) {
      try {
        await modelApi.removeMyKey(orgId, providerId);
      } catch (error) {
        return failure(error);
      }
      void reloadModelCatalog(orgId);
    }
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, myKeys: (st.myKeys ?? []).map((p) => (p.id === providerId ? notConnected([p])[0] : p)) };
    });
    return { ok: true };
  },
};

/** MOCK: the chosen default, else the first model of the first connected provider, as the API would pick. */
function demoDefaultModel(st: State): DefaultModel | null {
  const chosen = st.models.find((m) => m.id === st.org.defaultModelId);
  if (chosen) return demoDefault(chosen, "organization");
  const picked = st.modelProviders.filter((p) => p.connected).flatMap((p) => st.models.filter((m) => m.provider === p.id))[0];
  return picked ? demoDefault(picked, "picked") : null;
}

/** One object per answer: a store hook has to get the same one back while nothing changed. */
const demoDefaults = new Map<string, DefaultModel>();
function demoDefault({ id, name }: Model, source: DefaultModel["source"]): DefaultModel {
  const key = `${source} ${id}`;
  if (!demoDefaults.has(key)) demoDefaults.set(key, { id, name, source });
  return demoDefaults.get(key)!;
}

/** Providers as they look without a key: no hint, no source, no check. (Hoisted: the demo's seed uses it.) */
function notConnected(providers: ModelProvider[]): ModelProvider[] {
  return providers.map(({ id, kind, name, hint, keysPage, searchesWeb }) => ({ id, kind, name, hint, keysPage, searchesWeb, connected: false }));
}

/* ---------- Local agents on your desktops (ADR 0033) ----------
 * A desktop is a member's computer linked in the desktop app: it runs their local agents (Claude
 * Code, Codex…) for their own runs. The list comes from the API (`/desktops`, yours in every org);
 * what this computer has comes from the app itself (`lib/desktop.ts`), live. Linking makes a
 * desktop on the API and hands its token straight to the app; unlinking deletes it, and forgets it
 * on this computer when it's this one. Signing out in the app unlinks first (see signOut).
 * In the demo, Ali's PC is listed and nothing reaches the app: linking needs an account.
 */

/**
 * The one command that links a computer that's always on (ADR 0052), with a new code in it. `before`: the
 * computers there are already, to see the new one come. `sample`: the demo's, with no code.
 */
export type NewLinkCode =
  | { ok: true; command: string; expiresAt: string; reach: ReturnType<typeof reachableFrom>; before: string[]; sample?: true }
  | { ok: false; error: string };

const LINKING_NEEDS_AN_ACCOUNT = "Linking a computer needs an account. Sign up, then use this computer here.";
const UPDATE_THE_APP = "This version of the desktop app can't run local agents. Update it from the downloads page.";

function setDesktops(change: (items: Desktop[]) => Desktop[]) {
  set((st) => ({ ...st, desktops: { status: "ready", items: change(st.desktops.items) } }));
}

/** The API's origin, which the desktop app checks before it keeps a link. */
function apiOrigin(): string {
  try {
    return new URL(apiBaseUrl()).origin;
  } catch {
    return window.location.origin;
  }
}

const plainError = (error: unknown, fallback: string): ActionResult => ({ ok: false, error: error instanceof Error && error.message ? error.message : fallback });

/** Waits for `work`, but at most `ms`: whatever it does, the caller goes on. */
function atMost(ms: number, work: Promise<unknown>): Promise<void> {
  return new Promise((done) => {
    const timer = setTimeout(done, ms);
    const finish = () => {
      clearTimeout(timer);
      done();
    };
    work.then(finish, finish);
  });
}

/**
 * Signing out in the desktop app: this computer stops working for you first. The desktop is deleted
 * on the API while the session still works (any error is ignored, the app forgets it anyway), then
 * the app forgets its token. The whole step gets 5 seconds: sign-out never waits on a stuck app
 * or a slow network for longer.
 */
async function unlinkThisComputerOnSignOut() {
  if (!localAgents.available()) return;
  await atMost(
    5_000,
    (async () => {
      const here = await localAgents.getState().catch(() => null);
      if (!here?.linked || !here.desktopId) return;
      await desktopApi.remove(here.desktopId).catch(() => {});
      putBridgeState(await localAgents.unlink().catch(() => null));
    })(),
  );
}

/**
 * A value that lives outside `state`, in the desktop app (this computer's tools, the app's update),
 * read once and followed while anything shows it. `read` is the first value in the browser;
 * `follow` starts listening and returns how to stop.
 */
function appValue<T>(read: () => T, follow: (put: (change: (value: T) => T) => void) => () => void) {
  let value: T | null = null;
  let stop: (() => void) | null = null;
  const listeners = new Set<() => void>();
  const get = () => (value ??= read());
  const put = (change: (value: T) => T) => {
    const next = change(get());
    if (next === value) return;
    value = next;
    listeners.forEach((listener) => listener());
  };
  return {
    get,
    put,
    subscribe(listener: () => void) {
      listeners.add(listener);
      stop ??= follow(put);
      return () => {
        listeners.delete(listener);
        if (listeners.size > 0) return;
        stop?.();
        stop = null;
      };
    },
    reset() {
      stop?.();
      stop = null;
      value = null;
    },
  };
}

/**
 * What the desktop app says about this computer. `known` is false only while the page is rendered
 * on the server (it can't tell a browser from the app yet). `inDesktopApp` without `available`: an
 * app from before local agents. `state` is null until the app has answered (and in a browser);
 * `failed` says it didn't answer. `brokenLinkId`: a desktop deleted on the API that this computer
 * couldn't forget (its link no longer works; "Unlink here" tries again).
 */
export interface LocalAgentsBridge {
  known: boolean;
  inDesktopApp: boolean;
  available: boolean;
  appVersion: string | null;
  state: LocalAgentsState | null;
  failed: boolean;
  brokenLinkId: string | null;
}

const NOT_KNOWN: LocalAgentsBridge = { known: false, inDesktopApp: false, available: false, appVersion: null, state: null, failed: false, brokenLinkId: null };

const askForThisComputer = () =>
  localAgents.getState().then(putBridgeState, () => thisComputer.put((view) => (view.state ? view : { ...view, failed: true })));

const thisComputer = appValue<LocalAgentsBridge>(
  () => ({ ...NOT_KNOWN, known: true, inDesktopApp: isDesktop(), available: localAgents.available(), appVersion: desktopAppVersion() }),
  // Every change goes through putBridgeState, which also lets the lists catch up.
  () => {
    if (!localAgents.available()) return () => {};
    void askForThisComputer();
    return localAgents.onChange(putBridgeState);
  },
);

/** What the app's tools look like to the API, the last time it was asked: when it changes, the lists catch up. */
let reportedTools = "";

function putBridgeState(next: LocalAgentsState | null) {
  if (!next) return;
  thisComputer.put((view) => ({ ...view, state: next, failed: false, brokenLinkId: next.linked ? view.brokenLinkId : null }));
  catchUpWithThisComputer(next);
}

/*
 * When this computer's link or tools change (linked, back online, a tool signed in), the app tells
 * the API a moment later: then your desktops and the model picker's "On your computer" are read again.
 */
function catchUpWithThisComputer(next: LocalAgentsState) {
  const tools = next.linked ? `${next.desktopId} ${next.connection} ${next.agents.map((a) => `${a.id}:${a.status}:${a.models.length}`).join(",")}` : "";
  if (tools === reportedTools) return;
  reportedTools = tools;
  if (!tools || isDemoMode() || state.authStatus !== "signed-in") return;
  const orgId = state.org.id;
  later(() => {
    // Signed out (or moved org) meanwhile: nothing to catch up with.
    if (state.authStatus !== "signed-in" || state.org.id !== orgId) return;
    void desktopActions.loadDesktops({ force: true });
    void reloadModelCatalog(orgId);
  }, 1_500);
}

/** The desktop app's own update. `failed`: the app didn't answer when asked. */
export interface AppUpdateView {
  available: boolean;
  update: AppUpdate | null;
  failed: boolean;
}

const showUpdate = (next: AppUpdate | null) => next && appUpdate.put((view) => ({ ...view, update: next, failed: false }));
const askForUpdate = () => appUpdates.getState().then(showUpdate, () => appUpdate.put((view) => (view.update ? view : { ...view, failed: true })));

const appUpdate = appValue<AppUpdateView>(
  () => ({ available: appUpdates.available(), update: null, failed: false }),
  () => {
    if (!appUpdates.available()) return () => {};
    void askForUpdate();
    return appUpdates.onChange(showUpdate);
  },
);

const NO_UPDATES: AppUpdateView = { available: false, update: null, failed: false };

const desktopActions = {
  /** Your linked desktops (Settings → Local agents). The demo has Ali's PC and a mini PC that's always on. */
  loadDesktops({ force = false }: { force?: boolean } = {}): Promise<void> {
    if (isDemoMode() || state.authStatus !== "signed-in") return Promise.resolve();
    const userId = state.currentUserId;
    if (force) forgetLoad(`desktops:${userId}`);
    return loadOnce(`desktops:${userId}`, 5_000, async () => {
      const listed = await desktopApi.list().catch(() => null);
      if (state.currentUserId !== userId) return;
      set((st) => ({
        ...st,
        desktops: listed ? { status: "ready", items: listed.desktops.map(toDesktop) } : { ...st.desktops, status: st.desktops.items.length > 0 ? "ready" : "error" },
      }));
    });
  },

  /**
   * "Use this computer": a desktop on the API named after this computer, whose token goes straight to
   * the desktop app. On a computer linked to someone else, this one replaces it. If the app won't
   * take it, the desktop is deleted again, so none is left that nothing can use.
   */
  async linkThisComputer(): Promise<ActionResult> {
    if (!localAgents.available()) return { ok: false, error: UPDATE_THE_APP };
    if (isDemoMode()) return { ok: false, error: LINKING_NEEDS_AN_ACCOUNT };
    const here = thisComputer.get().state ?? (await localAgents.getState().catch(() => null));
    if (!here) return { ok: false, error: "The desktop app didn't answer. Try again." };
    let desktop: Desktop;
    let token: string;
    try {
      const created = await desktopApi.create({ name: here.computerName.slice(0, 60), platform: here.platform, appVersion: here.appVersion });
      desktop = toDesktop(created.desktop);
      token = created.token;
    } catch (error) {
      return failure(error);
    }
    try {
      putBridgeState(await localAgents.link({ desktopId: desktop.id, token, apiOrigin: apiOrigin() }));
    } catch (error) {
      await desktopApi.remove(desktop.id).catch(() => {});
      return plainError(error, "The desktop app couldn't link this computer.");
    }
    setDesktops((items) => [desktop, ...items.filter((d) => d.id !== desktop.id)]);
    return { ok: true };
  },

  /** "Add a computer that's always on": the command to run there, with a code that works once. */
  async newLinkCode(): Promise<NewLinkCode> {
    if (isDemoMode()) {
      const sample = linkCommand({ code: "XXXX-XXXX-XXXX-XXXX", web: PUBLIC_SERVER, api: PUBLIC_SERVER });
      return { ok: true, command: sample, expiresAt: new Date(Date.now() + 600_000).toISOString(), reach: "anywhere", before: [], sample: true };
    }
    try {
      const [{ code, expiresAt }] = await Promise.all([desktopApi.linkCode(), desktopActions.loadDesktops({ force: true })]);
      const api = apiOrigin();
      return {
        ok: true, command: linkCommand({ code, web: window.location.origin, api }), expiresAt: asUtc(expiresAt), reach: reachableFrom(api),
        before: state.desktops.items.map((d) => d.id),
      };
    } catch (error) {
      return failure(error);
    }
  },

  /** Unlink a desktop: its token stops working, and this computer forgets it when it's this one. */
  async unlinkDesktop(desktopId: string): Promise<ActionResult> {
    if (!isDemoMode()) {
      try {
        await desktopApi.remove(desktopId);
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 404)) return failure(error);
      }
    }
    setDesktops((items) => items.filter((d) => d.id !== desktopId));
    // Its tools' models go from the picker (the demo works them out; the API is asked again).
    if (isDemoMode()) set((st) => ({ ...st, models: [...st.models.filter((m) => m.provider !== LOCAL_PROVIDER), ...localAgentModels(st.desktops.items)] }));
    else void reloadModelCatalog(state.org.id);
    // This computer forgets it too. Asked fresh: the page may not be following the app right now.
    const here = await localAgents.getState().catch(() => null);
    if (here?.desktopId !== desktopId) return { ok: true };
    try {
      putBridgeState(await localAgents.unlink());
      return { ok: true };
    } catch (error) {
      // Gone on your account, still here: its link no longer works, and "Unlink here" tries again.
      thisComputer.put((view) => ({ ...view, brokenLinkId: desktopId }));
      return { ok: false, error: `This computer couldn't forget its link: ${error instanceof Error ? error.message : "the app didn't answer."}` };
    }
  },

  /** "Unlink here": this computer forgets a link that no longer works on your account. */
  async forgetThisComputer(): Promise<ActionResult> {
    try {
      putBridgeState(await localAgents.unlink());
      thisComputer.put((view) => ({ ...view, brokenLinkId: null }));
      return { ok: true };
    } catch (error) {
      return plainError(error, "This computer couldn't forget its link.");
    }
  },

  /** Try again after the desktop app didn't answer: ask it for this computer and its update. */
  async retryDesktopApp(): Promise<void> {
    await Promise.all([askForThisComputer(), askForUpdate()]);
  },

  async renameDesktop(desktopId: string, name: string): Promise<ActionResult> {
    const clean = name.trim();
    if (!clean) return { ok: false, error: "Give this computer a name." };
    if (clean.length > 60) return { ok: false, error: "Keep the name to 60 characters or fewer." };
    if (isDemoMode()) {
      setDesktops((items) => items.map((d) => (d.id === desktopId ? { ...d, name: clean } : d)));
      return { ok: true };
    }
    try {
      const saved = toDesktop(await desktopApi.rename(desktopId, clean));
      setDesktops((items) => items.map((d) => (d.id === desktopId ? saved : d)));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Check which of this computer's tools are installed and signed in, again. */
  checkLocalAgents: () => askTheApp(() => localAgents.detect(), "Couldn't check the tools."),
  /** Pick where the tools work (a native folder picker; cancelling keeps the folder). */
  chooseLocalAgentsFolder: () => askTheApp(() => localAgents.chooseFolder(), "Couldn't change the folder."),
  /** Sign your bots' own browser on this computer out of every site (ADR 0058). */
  forgetBrowserSites: () => askTheApp(() => localAgents.forgetSites(), "Couldn't forget the sign-ins."),
  /** On this site the bots' own browser asks no more about what was refused there before (ADR 0064). */
  stopAskingOnSite: (site: string) => askTheApp(() => localAgents.stopAsking(site), "Couldn't change that."),
  async openLocalAgentsFolder(): Promise<ActionResult> {
    try {
      await localAgents.openFolder();
      return { ok: true };
    } catch (error) {
      return plainError(error, "Couldn't open the folder.");
    }
  },

  /** Ask for a new version of the desktop app now. */
  async checkForUpdates(): Promise<ActionResult> {
    try {
      const next = await appUpdates.check();
      if (next) appUpdate.put((view) => ({ ...view, update: next }));
      return { ok: true };
    } catch (error) {
      return plainError(error, "Couldn't check for updates.");
    }
  },

  /** Quit, install the downloaded version and open again. */
  async installUpdate(): Promise<ActionResult> {
    try {
      await appUpdates.install();
      return { ok: true };
    } catch (error) {
      return plainError(error, "Couldn't restart to update.");
    }
  },
};

async function askTheApp(call: () => Promise<LocalAgentsState | null>, fallback: string): Promise<ActionResult> {
  try {
    putBridgeState(await call());
    return { ok: true };
  } catch (error) {
    return plainError(error, fallback);
  }
}

/* ---------- Usage and budgets ----------
 * What the org's bots spent (Settings → Usage & budgets, a bot's "Budget this month") and the
 * org's monthly budget. On the API the report is loaded with the org, again when a usage screen
 * opens, and shortly after replies finish. A budget of 0 (bots) or none (the org) is no limit.
 */


/** MOCK: the demo's 14 days, and this month as the sum of what the demo bots spent. */
function mockUsage(): UsageSummary {
  return { days: mock.usage, monthToDateUsd: mock.bots.reduce((sum, b) => sum + b.spentThisMonthUsd, 0), unpricedTokens: 0 };
}

function withSpend(bots: Bot[], spentByBot: Record<string, number>): Bot[] {
  return bots.map((b) => (b.id in spentByBot && b.spentThisMonthUsd !== spentByBot[b.id] ? { ...b, spentThisMonthUsd: spentByBot[b.id] } : b));
}

async function loadUsage(orgId: string) {
  const report = await usageApi.org(orgId).catch(() => null);
  set((st) => {
    if (st.org.id !== orgId) return st; // switched org while loading
    if (!report) return { ...st, usageLoading: false };
    const { summary, spentByBot } = toUsage(report);
    return { ...st, usage: summary, usageLoading: false, spentByBot, bots: withSpend(st.bots, spentByBot) };
  });
}

/** Replies cost money: load the report again a moment after they finish, once for a burst of them. */
const USAGE_REFRESH_MS = 2_000;
let usageRefresh: ReturnType<typeof setTimeout> | undefined;

function scheduleUsageRefresh(orgId: string) {
  if (usageRefresh) return;
  usageRefresh = setTimeout(() => {
    usageRefresh = undefined;
    if (state.org.id === orgId && !isDemoMode()) void loadUsage(orgId);
  }, USAGE_REFRESH_MS);
}

const usageActions = {
  /** Fetch the usage report again (a usage screen opened). Before any organization is open there is
   * nothing to ask for: opening one loads its usage. */
  loadUsage(): Promise<void> {
    if (isDemoMode() || !state.org.id) return Promise.resolve();
    return loadUsage(state.org.id);
  },

  /** What all the org's bots may spend a month; null or 0 removes the limit. Owners and admins. */
  async setOrgBudget(usd: number | null): Promise<ActionResult> {
    const budget = usd ? Math.round(usd) : undefined;
    if (!isDemoMode()) {
      try {
        await orgApi.update(state.org.id, { monthlyBudgetUsd: budget ?? null });
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({ ...st, usage: { ...st.usage, orgBudgetUsd: budget } }));
    return { ok: true };
  },
};

/* ---------- Files and storage (ADR 0017) ----------
 * Where the org keeps bots' files (Settings → Computers) and each bot's files (its Computer tab).
 * On the API an S3 secret goes in once and never comes back: the store only holds the access key's
 * last 4 characters. MOCK: storage starts as Local and an S3 bucket "works" unless its secret starts
 * with "bad"; uploads and deletes happen in memory, and files open from blob: URLs.
 */

/** What you fill in to choose storage. An empty secret keeps the saved one (storage that is already S3, or already Cloudinary). */
export type StorageInput =
  | { provider: "local" }
  | { provider: "database" }
  | { provider: "s3"; s3: { endpoint: string; region: string; bucket: string; prefix: string; accessKeyId: string; secretAccessKey: string } }
  | { provider: "cloudinary"; cloudinary: { cloudName: string; apiKey: string; apiSecret: string } };

/** The API's FILE_MAX_MB, for the demo's uploads. */
const FILE_MAX_MB = 25;

/** The latest list request per bot, so an older one answering late can't undo an upload or a delete. */
const fileLoads = new Map<string, number>();

/** MOCK: the demo's files, one list per bot. (Hoisted: the demo's seed uses it.) */
function demoFileLists(): Record<string, BotFileList> {
  const lists: Record<string, BotFileList> = {};
  for (const file of mock.files) {
    const botId = file.botId ?? "";
    lists[botId] = { status: "ready", items: [...(lists[botId]?.items ?? []), file] };
  }
  return lists;
}

/** MOCK: a link the browser can open for a demo file. None where blob: URLs don't exist (tests). */
const canMakeDemoUrls = () => typeof URL.createObjectURL === "function";
const demoFileUrl = (blob: Blob) => (canMakeDemoUrls() ? URL.createObjectURL(blob) : "");
function forgetDemoUrl(file?: BotFile) {
  if (file?.url.startsWith("blob:")) URL.revokeObjectURL(file.url);
}

function setFileList(botId: string, list: BotFileList) {
  set((st) => ({ ...st, fileLists: { ...st.fileLists, [botId]: list } }));
}

/** Changes the items of a bot's list, if it has one. */
function updateFileList(botId: string, change: (items: BotFile[]) => BotFile[]) {
  set((st) => {
    const list = st.fileLists[botId];
    return list ? { ...st, fileLists: { ...st.fileLists, [botId]: { ...list, items: change(list.items) } } } : st;
  });
}

/** After an upload or delete: a list sent for before it is ignored, and one still loading is asked for again. */
function supersedeFileLoads(botId: string) {
  if (isDemoMode()) return;
  fileLoads.set(botId, (fileLoads.get(botId) ?? 0) + 1);
  if (state.fileLists[botId]?.status === "loading") void fileActions.loadFiles(botId);
}

/** A saved file in its list: in place of the one at its path (saving a path again replaces it), in path order. */
function withFile(items: BotFile[], saved: BotFile): BotFile[] {
  const others = items.filter((f) => f.id !== saved.id && f.path !== saved.path);
  return [...others, saved].sort((a, b) => a.path.localeCompare(b.path));
}

/** MOCK: the bot's folder (or the shared one) gets the file, at `path`. */
function saveMockFile(botId: string | undefined, file: File, path: string, keepBoth = false): BotFile {
  const items = state.fileLists[botId ?? ""]?.items ?? [];
  // Like the API: keep both means a free name next to a taken one, never a replacement.
  if (keepBoth && items.some((f) => f.path === path)) path = freePath(path, items.map((f) => f.path));
  const replaced = items.find((f) => f.path === path);
  forgetDemoUrl(replaced);
  const at = now();
  const folder = botId ? `botdesk/${state.bots.find((b) => b.id === botId)?.handle ?? "bot"}` : "botdesk/_shared";
  return {
    id: replaced?.id ?? `file_${id()}`, ...(botId ? { botId } : {}), path, folder, contentType: file.type || "application/octet-stream",
    sizeBytes: file.size, available: true, createdAt: replaced?.createdAt ?? at, updatedAt: at, url: demoFileUrl(file),
  };
}

/** MOCK: "checks" the bucket like the API would, then switches to it (or back to Local). */
function saveMockStorage(input: StorageInput): ActionResult {
  const current = state.storage.current;
  if (input.provider === "local" || input.provider === "database") {
    // The server's own storage: Local, or built into its database where it has no disk.
    const localAvailable = current?.localAvailable ?? true;
    const provider = localAvailable ? "local" : "database";
    set((st) => ({ ...st, storage: { status: "ready", current: { provider, localAvailable, ...(current?.builtIn ? { builtIn: current.builtIn } : {}) } } }));
    return { ok: true };
  }
  if (input.provider === "cloudinary") {
    const { cloudName, apiKey, apiSecret } = input.cloudinary;
    if (!/^[A-Za-z0-9_-]{1,100}$/.test(cloudName.trim()) || apiKey.trim().length < 4) return { ok: false, error: "Fill in the Cloudinary details." };
    if (!apiSecret.trim() && current?.provider !== "cloudinary") return { ok: false, error: "Add the API secret." };
    if (apiSecret.trim().startsWith("bad")) return { ok: false, error: `Cloudinary refused the keys for ${cloudName.trim()}. Check the API key and secret.` };
    const cloudinary = { cloudName: cloudName.trim(), apiKeyHint: apiKey.trim().slice(-4) };
    set((st) => ({ ...st, storage: { status: "ready", current: { provider: "cloudinary", cloudinary, localAvailable: current?.localAvailable ?? true, checkedAt: now() } } }));
    return { ok: true };
  }
  const { endpoint, region, bucket, prefix, accessKeyId, secretAccessKey } = input.s3;
  if (!region.trim() || bucket.trim().length < 3 || accessKeyId.trim().length < 4) return { ok: false, error: "Fill in the bucket's details." };
  if (!secretAccessKey.trim() && current?.provider !== "s3") return { ok: false, error: "Add the secret access key." };
  if (secretAccessKey.trim().startsWith("bad")) {
    return { ok: false, error: "Couldn't write to the bucket: the access key or secret is wrong (403 Forbidden)." };
  }
  const s3 = {
    endpoint: endpoint.trim().replace(/\/+$/, ""), region: region.trim(), bucket: bucket.trim(),
    prefix: prefix.trim().replace(/^\/+|\/+$/g, ""), accessKeyHint: accessKeyId.trim().slice(-4),
  };
  set((st) => ({ ...st, storage: { status: "ready", current: { provider: "s3", s3, localAvailable: current?.localAvailable ?? true, checkedAt: now() } } }));
  return { ok: true };
}

/** The most bytes a file may have here, when that's known: the demo's limit, or the built-in storage's. */
async function fileLimit(file: File): Promise<number | undefined> {
  if (isDemoMode()) return FILE_MAX_MB * 1024 * 1024;
  if (file.size <= 1024 * 1024) return undefined; // fits anywhere
  if (!state.storage.current) await fileActions.loadStorage();
  const { current } = state.storage;
  return current?.provider === "database" ? current.builtIn?.fileMaxBytes : undefined;
}

type Fitting = { ok: true; file: File; madeSmaller: boolean } | { ok: false; error: string };

/**
 * The file as it can be sent: itself, a smaller copy of a photo that's too big, or why it can't be. Said before
 * it's sent, because a host in front of the API can drop a big upload without a reason.
 */
async function toFit(file: File): Promise<Fitting> {
  const max = await fileLimit(file);
  if (!max || file.size <= max) return { ok: true, file, madeSmaller: false };
  const smaller = await smallerPhoto(file, max);
  if (smaller) return { ok: true, file: smaller, madeSmaller: true };
  return { ok: false, error: `That file is ${formatBytes(file.size)}, and files here can be up to ${formatBytes(max)}. Choose a smaller one.` };
}

const fileActions = {
  /** Where the org keeps files. The demo's is in its seed. */
  async loadStorage(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await fileApi.storage(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, storage: loaded ? { status: "ready", current: toFileStorage(loaded) } : { ...st.storage, status: "error" } };
    });
  },

  /** Choose Local or an S3-compatible bucket (owners and admins). The API checks it live first, which can take a few seconds. */
  async saveStorage(input: StorageInput): Promise<ActionResult> {
    if (isDemoMode()) return saveMockStorage(input);
    const orgId = state.org.id;
    const body = input.provider === "local" || input.provider === "database" ? input : input.provider === "cloudinary" ? {
      provider: input.provider,
      cloudinary: {
        cloudName: input.cloudinary.cloudName.trim(), apiKey: input.cloudinary.apiKey.trim(),
        ...(input.cloudinary.apiSecret.trim() ? { apiSecret: input.cloudinary.apiSecret.trim() } : {}),
      },
    } : {
      provider: input.provider,
      s3: {
        endpoint: input.s3.endpoint.trim(), region: input.s3.region.trim(), bucket: input.s3.bucket.trim(),
        prefix: input.s3.prefix.trim(), accessKeyId: input.s3.accessKeyId.trim(),
        ...(input.s3.secretAccessKey.trim() ? { secretAccessKey: input.s3.secretAccessKey.trim() } : {}),
      },
    };
    try {
      const saved = toFileStorage(await fileApi.chooseStorage(orgId, body));
      // Files saved before stay where they were, so whether each can be opened changed: lists load again.
      set((st) => (st.org.id === orgId ? { ...st, storage: { status: "ready", current: saved }, fileLists: {} } : st));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** A bot's files, by path ("": the shared folder's). */
  async loadFiles(botId: string): Promise<void> {
    if (isDemoMode()) {
      if (!state.fileLists[botId]) setFileList(botId, { status: "ready", items: [] });
      if (!canMakeDemoUrls()) return;
      // The demo's own files get their links the first time they're shown (blob: URLs exist only in the browser).
      return updateFileList(botId, (items) => items.map((f) => {
        const text = mock.fileContents[f.id];
        return f.url || !f.available || text === undefined ? f : { ...f, url: demoFileUrl(new Blob([text], { type: f.contentType })) };
      }));
    }
    const orgId = state.org.id;
    const request = (fileLoads.get(botId) ?? 0) + 1;
    fileLoads.set(botId, request);
    const current = () => fileLoads.get(botId) === request && state.org.id === orgId;
    setFileList(botId, { status: "loading", items: state.fileLists[botId]?.items ?? [] });
    try {
      const items = (await fileApi.list(orgId, botId)).map((f) => toBotFile(f, fileApi.contentUrl(orgId, f.id)));
      if (current()) setFileList(botId, { status: "ready", items });
    } catch (error) {
      if (current()) setFileList(botId, { status: "error", items: [], error: failure(error).error });
    }
  },

  /**
   * Give a bot a file (no `botId`: the shared folder), at `path` or else its name (the same path again
   * replaces it, unless `keepBoth`: then it gets a free name next to it, as chat attachments must never
   * change after they're sent). Any member. A photo that's too big goes as a smaller copy. Answers the saved
   * file, so a chat message can attach it by id.
   */
  async uploadFile(
    botId: string | undefined,
    picked: File,
    pickedPath = picked.name,
    { keepBoth: keepBothAsked = false }: { keepBoth?: boolean } = {},
  ): Promise<UploadResult> {
    const folder = botId ?? "";
    const fitting = await toFit(picked);
    if (!fitting.ok) return fitting;
    const { file, madeSmaller } = fitting;
    const path = madeSmaller ? jpegName(pickedPath) : pickedPath;
    // "plan.png" that became "plan.jpg" must not replace another file that's called so.
    const keepBoth = keepBothAsked || path !== pickedPath;
    const done = (saved: BotFile): UploadResult => ({ ok: true, file: saved, ...(madeSmaller ? { madeSmaller } : {}) });
    let saved: BotFile;
    if (isDemoMode()) {
      saved = saveMockFile(botId, file, path, keepBoth);
      // The demo's lists are all there is, so one never opened yet starts here.
      if (!state.fileLists[folder]) setFileList(folder, { status: "ready", items: [] });
    } else {
      const orgId = state.org.id;
      try {
        const uploaded = await fileApi.upload(orgId, file, botId, path, keepBoth);
        saved = toBotFile(uploaded, fileApi.contentUrl(orgId, uploaded.id));
      } catch (error) {
        return failure(error);
      }
      if (state.org.id !== orgId) return done(saved);
    }
    updateFileList(folder, (items) => withFile(items, saved));
    supersedeFileLoads(folder);
    return done(saved);
  },

  /** Delete a file from the bot's folder and its storage (one in storage the org no longer uses only leaves the list). */
  async deleteFile(botId: string, fileId: string): Promise<ActionResult> {
    if (isDemoMode()) forgetDemoUrl(state.fileLists[botId]?.items.find((f) => f.id === fileId));
    else {
      try {
        await fileApi.remove(state.org.id, fileId);
      } catch (error) {
        return failure(error);
      }
    }
    updateFileList(botId, (items) => items.filter((f) => f.id !== fileId));
    supersedeFileLoads(botId);
    return { ok: true };
  },
};

/* ---------- A bot's browser (ADR 0017 §5) ----------
 * Watching a bot's browser and taking over (to sign in somewhere). It runs where the API runs, so
 * the demo has none to show. What a person types goes straight to the page and is never kept here.
 */

/** MOCK: the demo can't show a browser. */
const DEMO_BROWSER: BotBrowser = { available: false, open: false, width: 1280, height: 800, screenUrl: "" };

function sameBrowser(a: BotBrowser | undefined, b: BotBrowser) {
  return a !== undefined && (Object.keys(b) as (keyof BotBrowser)[]).every((k) => a[k] === b[k]) && Object.keys(a).length === Object.keys(b).length;
}

/** The browser as just seen. Polled every few seconds, so an unchanged one changes nothing (and re-renders nothing). */
function putBrowser(orgId: string, botId: string, seen: BotBrowser) {
  set((st) => {
    const load = st.browsers[botId];
    if (st.org.id !== orgId || (load?.status === "ready" && sameBrowser(load.current, seen))) return st;
    return { ...st, browsers: { ...st.browsers, [botId]: { status: "ready", current: seen } } };
  });
}

/** What you fill in to choose where browsers run. An empty `apiKey` keeps the saved one (the same provider). */
export type BrowserProviderInput =
  | { provider: "local" }
  | { provider: "steel" | "browserbase" | "kernel"; apiKey: string; projectId: string };

/** MOCK: "checks" the key like the API would (it starts a browser there), then switches. */
function saveMockBrowserProvider(input: BrowserProviderInput): ActionResult {
  const current = state.browserProvider.current;
  const localAvailable = current?.localAvailable ?? true;
  if (input.provider === "local") {
    if (!localAvailable) return { ok: false, error: "This server doesn't run browsers itself. Choose a cloud browser provider." };
    set((st) => ({ ...st, browserProvider: { status: "ready", current: { provider: "local", projectId: "", localAvailable } } }));
    return { ok: true };
  }
  const key = input.apiKey.trim();
  const keepsKey = !key && current?.provider === input.provider && current.keyHint !== undefined;
  if (!key && !keepsKey) return { ok: false, error: "Add the provider's API key." };
  if (key.startsWith("bad")) return { ok: false, error: "The provider refused the key: 401 Unauthorized." };
  const keyHint = keepsKey ? current?.keyHint : key.slice(-4);
  const projectId = input.provider === "browserbase" ? input.projectId.trim() : "";
  set((st) => ({
    ...st,
    browserProvider: { status: "ready", current: { provider: input.provider, projectId, localAvailable, checkedAt: now(), ...(keyHint ? { keyHint } : {}) } },
  }));
  return { ok: true };
}

const browserActions = {
  /** Where the org's bots' browsers run. The demo's is in its seed. */
  async loadBrowserProvider(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await browserApi.provider(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, browserProvider: loaded ? { status: "ready", current: toBrowserProvider(loaded) } : { ...st.browserProvider, status: "error" } };
    });
  },

  /** Choose Local or a cloud provider (owners and admins). The API starts and stops a browser there first, which can take a few seconds. */
  async saveBrowserProvider(input: BrowserProviderInput): Promise<ActionResult> {
    if (isDemoMode()) return saveMockBrowserProvider(input);
    const orgId = state.org.id;
    const body = input.provider === "local" ? input : {
      provider: input.provider,
      ...(input.apiKey.trim() ? { apiKey: input.apiKey.trim() } : {}),
      ...(input.provider === "browserbase" ? { projectId: input.projectId.trim() } : {}),
    };
    try {
      const saved = toBrowserProvider(await browserApi.chooseProvider(orgId, body));
      // Bots' browsers now run elsewhere: what's known about each one is out of date.
      set((st) => (st.org.id === orgId ? { ...st, browserProvider: { status: "ready", current: saved }, browsers: {} } : st));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Whether the bot's browser can be watched here, whether it's open, and on which page. */
  async loadBrowser(botId: string): Promise<void> {
    if (isDemoMode()) return putBrowser(state.org.id, botId, DEMO_BROWSER);
    const orgId = state.org.id;
    if (!state.browsers[botId]) set((st) => ({ ...st, browsers: { ...st.browsers, [botId]: { status: "loading" } } }));
    try {
      putBrowser(orgId, botId, toBotBrowser(await browserApi.state(orgId, botId), browserApi.screenUrl(orgId, botId)));
    } catch (error) {
      set((st) => {
        if (st.org.id !== orgId) return st;
        return { ...st, browsers: { ...st.browsers, [botId]: { ...st.browsers[botId], status: "error", error: failure(error).error } } };
      });
    }
  },

  /** Take over: a click, text, a key, a scroll, or an address to open (which starts the browser). `ok: false` says why the API refused. */
  async sendBrowserInput(botId: string, input: BrowserInput): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "Not available in the demo." };
    const orgId = state.org.id;
    try {
      putBrowser(orgId, botId, toBotBrowser(await browserApi.input(orgId, botId, input), browserApi.screenUrl(orgId, botId)));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Close the bot's browser and forget every site it's signed in to. */
  async forgetSignIns(botId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (!isDemoMode()) {
      try {
        await browserApi.forget(orgId, botId);
      } catch (error) {
        return failure(error);
      }
    }
    const before = state.browsers[botId]?.current;
    if (before) putBrowser(orgId, botId, { available: before.available, open: false, width: before.width, height: before.height, screenUrl: "" });
    return { ok: true };
  },
};

/* ---------- Cloud computers (ADR 0020) ----------
 * The organization's provider (Orgo) with its own key, and each cloud bot's computer: start, stop,
 * delete, its screen and taking over. The key is sent once and never kept: the store holds its last 4.
 * MOCK: the demo has no provider, and cloud computers need an account.
 */

/** What a bot set to a cloud computer is told when the organization has no provider (ADR 0020 §6). */
const NO_COMPUTER_PROVIDER = "An owner or admin can add an Orgo key in Settings → Computers.";
/** Voice input (ADR 0021): the best speech model your keys reach writes down what you say. */
const voiceActions = {
  /** Whether the microphone works for you. Asked again each time a chat opens (the API keeps the answer a few minutes), so a key added meanwhile turns it on. */
  async loadVoice(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await voiceApi.status(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      if (!loaded) return { ...st, voice: { ...st.voice, status: st.voice.current ? "ready" : "error" } };
      const current = { available: loaded.available, provider: loaded.provider ?? undefined, model: loaded.model ?? undefined, message: loaded.message ?? undefined };
      return { ...st, voice: { status: "ready", current } };
    });
  },

  /** What you said in a recording. `hint`: names in the chat, so they're spelled right. The audio isn't kept. */
  async transcribe(audio: Blob, hint: string): Promise<{ ok: true; text: string } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: VOICE_NEEDS_AN_ACCOUNT };
    try {
      const { text } = await voiceApi.transcribe(state.org.id, audio, hint);
      return { ok: true, text };
    } catch (error) {
      return failure(error);
    }
  },
};

const COMPUTERS_NEED_AN_ACCOUNT = "Cloud computers need an account: they run on your organization's own Orgo key.";
const NO_COMPUTER: CloudComputer = { status: "none", apps: [], previews: [] };

/** A picture of a bot's computer screen, or why there isn't one (`status` 409: it isn't running). */
export type ScreenResult = { ok: true; picture: Blob } | { ok: false; status: number; error: string };

/*
 * Answers about a bot's computer can arrive out of order (a slow check, then Start's answer). Every
 * request takes a number; an answer is shown only if no later one has been shown already, and a
 * check's answer isn't shown while Start, Stop or Delete is on its way (it may be from before it).
 */
const computerAsked = new Map<string, number>();
const computerShown = new Map<string, number>();
const computerChanging = new Map<string, number>();
let computerTicket = 0;

function askComputer(botId: string): number {
  computerAsked.set(botId, ++computerTicket);
  return computerTicket;
}

/** True when this answer is the newest one to show (and marks it shown). */
function showsComputer(botId: string, ticket: number, isCheck: boolean): boolean {
  if (ticket <= (computerShown.get(botId) ?? 0)) return false;
  if (isCheck && (computerChanging.get(botId) ?? 0) > 0) return false;
  computerShown.set(botId, ticket);
  return true;
}

function putComputer(orgId: string, botId: string, seen: CloudComputer) {
  set((st) => {
    if (st.org.id !== orgId) return st;
    const before = st.computers[botId];
    // Checked every few seconds: an unchanged answer changes nothing (and re-renders nothing).
    if (before?.status === "ready" && JSON.stringify(before.current) === JSON.stringify(seen)) return st;
    return { ...st, computers: { ...st.computers, [botId]: { status: "ready", current: seen } } };
  });
}

/** Start, stop or delete: the answer is the computer as it is now (after Delete, none). */
async function changeComputer(botId: string, change: (orgId: string) => Promise<CloudComputer>): Promise<ActionResult> {
  if (isDemoMode()) return { ok: false, error: COMPUTERS_NEED_AN_ACCOUNT };
  const orgId = state.org.id;
  const ticket = askComputer(botId);
  computerChanging.set(botId, (computerChanging.get(botId) ?? 0) + 1);
  try {
    const seen = await change(orgId);
    if (showsComputer(botId, ticket, false)) putComputer(orgId, botId, seen);
    return { ok: true };
  } catch (error) {
    return failure(error);
  } finally {
    computerChanging.set(botId, (computerChanging.get(botId) ?? 1) - 1);
  }
}

const computerActions = {
  /** Who rents the org's cloud computers, if anyone. The demo's is in its seed (none). */
  async loadComputerProvider(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await computerApi.provider(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, computerProvider: loaded ? { status: "ready", current: toComputerProvider(loaded) } : { ...st.computerProvider, status: "error" } };
    });
  },

  /** Owners and admins: the organization's Orgo key. The API checks it live first; a 400 says why it didn't work. */
  async saveComputerProvider(apiKey: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: COMPUTERS_NEED_AN_ACCOUNT };
    const orgId = state.org.id;
    try {
      const saved = toComputerProvider(await computerApi.chooseProvider(orgId, { provider: "orgo", apiKey: apiKey.trim() }));
      set((st) => (st.org.id === orgId ? { ...st, computerProvider: { status: "ready", current: saved } } : st));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: stops the bots' computers, then forgets the key. */
  async removeComputerProvider(): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: COMPUTERS_NEED_AN_ACCOUNT };
    const orgId = state.org.id;
    try {
      await computerApi.removeProvider(orgId);
    } catch (error) {
      return failure(error);
    }
    // Every computer was stopped: what's known about each is out of date.
    set((st) => (st.org.id === orgId ? { ...st, computerProvider: { status: "ready", current: {} }, computers: {} } : st));
    return { ok: true };
  },

  /** A cloud bot's computer: whether it has one, and whether it's running. */
  /**
   * The bot's recent commands on its computer, oldest first (only from chats you're in), or null
   * when they couldn't be read. The terminal asks again every few seconds while it's open. API only.
   */
  async loadComputerActivity(botId: string): Promise<ComputerCommand[] | null> {
    if (isDemoMode()) return [];
    const loaded = await computerApi.activity(state.org.id, botId).catch(() => null);
    return loaded
      ? loaded.items.map((item) => ({
          id: item.id, tool: item.tool, command: item.command, cwd: item.cwd ?? undefined, status: item.status,
          exitCode: item.exitCode ?? undefined, output: item.output ?? undefined, seconds: item.seconds ?? undefined,
          error: item.error ?? undefined, at: item.at,
        }))
      : null;
  },

  async loadComputer(botId: string): Promise<void> {
    if (isDemoMode()) return putComputer(state.org.id, botId, NO_COMPUTER);
    const orgId = state.org.id;
    if (!state.computers[botId]) set((st) => ({ ...st, computers: { ...st.computers, [botId]: { status: "loading" } } }));
    const ticket = askComputer(botId);
    try {
      const seen = toCloudComputer(await computerApi.state(orgId, botId));
      if (showsComputer(botId, ticket, true)) putComputer(orgId, botId, seen);
    } catch (error) {
      if (!showsComputer(botId, ticket, true)) return;
      set((st) => {
        if (st.org.id !== orgId) return st;
        return { ...st, computers: { ...st.computers, [botId]: { ...st.computers[botId], status: "error", error: failure(error).error } } };
      });
    }
  },

  /** Start it (made on first use, which takes a while). */
  startComputer: (botId: string) => changeComputer(botId, async (orgId) => toCloudComputer(await computerApi.start(orgId, botId))),
  stopComputer: (botId: string) => changeComputer(botId, async (orgId) => toCloudComputer(await computerApi.stop(orgId, botId))),
  /** Deletes it with everything on its disk (its Files stay). The next Start makes a new one. */
  deleteComputer: (botId: string) =>
    changeComputer(botId, async (orgId) => {
      await computerApi.remove(orgId, botId);
      return NO_COMPUTER;
    }),

  /** The screen now. A 409 means it isn't running any more (the screen asks for the state once, see use-computer-screen). */
  async computerScreen(botId: string, signal?: AbortSignal): Promise<ScreenResult> {
    if (isDemoMode()) return { ok: false, status: 0, error: COMPUTERS_NEED_AN_ACCOUNT };
    try {
      return { ok: true, picture: await computerApi.screen(state.org.id, botId, signal) };
    } catch (error) {
      return { ok: false, status: error instanceof ApiError ? error.status : 0, error: failure(error).error };
    }
  },

  /** Take over: a click, text, a key or a scroll on the computer. `ok: false` says why the API refused. */
  async sendComputerInput(botId: string, input: ComputerInput): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: COMPUTERS_NEED_AN_ACCOUNT };
    try {
      await computerApi.input(state.org.id, botId, input);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },
};

/* ---------- Follow-ups (ADR 0054) ----------
 * One time at which a bot comes back to a chat by itself. Bots set them; people see them as a card in the
 * chat and in a list beside Routines, and can cancel one. The chat's stream says when one changes.
 */

/** Those in `threadId` as they are now, or without it every waiting one. The rest of what's known stays. */
async function loadFollowUps(orgId: string, threadId?: string) {
  const listed = await (threadId ? followUpApi.inChat(orgId, threadId) : followUpApi.waiting(orgId)).catch(() => null);
  const isListedAgain = (f: FollowUp) => listed && (threadId ? f.threadId === threadId : f.status === "waiting");
  set((st) => (st.org.id !== orgId ? st : {
    ...st,
    followUps: [...st.followUps.filter((f) => !isListedAgain(f)), ...(listed ?? []).map(toFollowUp)],
    followUpsLoaded: threadId && listed ? new Set([...st.followUpsLoaded, threadId]) : st.followUpsLoaded,
  }));
}

const changeFollowUp = (followUp: FollowUp) => set((st) => ({ ...st, followUps: upsertFollowUp(st.followUps, followUp) }));

const followUpActions = {
  /** What a chat's cards show, or (without a chat) every waiting one. */
  loadFollowUps(threadId?: string): Promise<void> {
    if (!isDemoMode()) return state.org.id ? loadFollowUps(state.org.id, threadId) : Promise.resolve();
    if (state.followUps.length === 0) set((st) => ({ ...st, followUps: mock.demoFollowUps(Date.now()) }));
    return Promise.resolve();
  },

  /** The bot doesn't come back for this any more. Anyone in the chat may. */
  async cancelFollowUp(followUpId: string): Promise<ActionResult> {
    const before = state.followUps.find((f) => f.id === followUpId);
    if (isDemoMode()) {
      if (before) changeFollowUp({ ...before, status: "cancelled" });
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      const cancelled = toFollowUp(await followUpApi.cancel(orgId, followUpId));
      if (state.org.id === orgId) changeFollowUp(cancelled);
      return { ok: true };
    } catch (error) {
      void loadFollowUps(orgId, before?.threadId); // it may have come back meanwhile
      return failure(error);
    }
  },

  /** The bot comes back now instead of waiting. Only the person it's for. */
  async runFollowUpNow(followUpId: string): Promise<ActionResult> {
    const before = state.followUps.find((f) => f.id === followUpId);
    if (isDemoMode()) {
      if (before) changeFollowUp({ ...before, status: "came_back", cameBackAt: now() });
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      await followUpApi.runNow(orgId, followUpId);
      await loadFollowUps(orgId, before?.threadId);
      return { ok: true };
    } catch (error) {
      void loadFollowUps(orgId, before?.threadId);
      return failure(error);
    }
  },
};

/* ---------- Lessons (ADR 0062) ----------
 * One sentence a bot works by because somebody corrected it and said yes. The chat's card asks, the bot's page
 * lists them. What you may see and do is yours, so the API is asked again instead of trusting an event.
 */

/** `lesson`: as it is now. `isFull`: its bot has no room, so one that's kept has to make way first. */
export type LessonResult = { ok: true; lesson?: Lesson } | { ok: false; error: string; isFull?: true };

const LESSONS_FULL = "lessons_full"; // the API's code

function putLessons(orgId: string, changed: Lesson[], loaded?: { threadId: string }) {
  const ids = new Set(changed.map((lesson) => lesson.id));
  set((st) => (st.org.id !== orgId ? st : {
    ...st,
    lessons: [...st.lessons.filter((lesson) => !ids.has(lesson.id)), ...changed],
    lessonsLoaded: loaded ? new Set([...st.lessonsLoaded, loaded.threadId]) : st.lessonsLoaded,
  }));
}

function setBotLessons(orgId: string, botId: string, load: BotLessonsLoad) {
  set((st) => (st.org.id === orgId ? { ...st, botLessons: { ...st.botLessons, [botId]: load } } : st));
}

async function fetchChatLessons(orgId: string, threadId: string) {
  const listed = await lessonApi.inChat(orgId, threadId).catch(() => null);
  if (listed) putLessons(orgId, listed.map(toLesson), { threadId });
}

/** A lesson changed: what shows it catches up, others it replaced included. */
async function lessonsChanged(orgId: string, botId: string, threadId?: string) {
  forgetLoad(`lessons:${orgId}`);
  await Promise.all([
    threadId ? fetchChatLessons(orgId, threadId) : undefined,
    state.botLessons[botId] ? lessonActions.loadBotLessons(botId) : undefined,
  ]);
}

/** One change of a lesson: in the demo here, on the API there, and the bot's page after it. `threadId`: the chat whose card it was made on. */
async function changeLesson(lessonId: string, inDemo: (all: Lesson[], me: string, at: string) => Lesson[], onApi: (orgId: string) => Promise<ApiLesson>, threadId?: string): Promise<LessonResult> {
  const find = () => state.lessons.find((lesson) => lesson.id === lessonId);
  const botId = find()?.botId;
  const orgId = state.org.id;
  if (isDemoMode()) {
    set((st) => ({ ...st, lessons: inDemo(st.lessons, st.currentUserId, now()) }));
    if (botId && state.botLessons[botId]) void lessonActions.loadBotLessons(botId);
    return { ok: true, lesson: find() };
  }
  try {
    const changed = toLesson(await onApi(orgId));
    putLessons(orgId, [changed]);
    void lessonsChanged(orgId, changed.botId);
    return { ok: true, lesson: changed };
  } catch (error) {
    if (error instanceof ApiError && error.code === LESSONS_FULL) return { ...failure(error), isFull: true };
    // Somebody may have changed it, or the one it replaces, meanwhile: the card shows how it stands before you answer again.
    if (botId) await lessonsChanged(orgId, botId, threadId);
    return failure(error);
  }
}

const lessonActions = {
  /** What a chat's lesson cards show. Each card asks as it appears; one request serves them all. */
  loadLessons(threadId: string): Promise<void> {
    const orgId = state.org.id;
    if (isDemoMode() || !orgId) return Promise.resolve();
    return loadOnce(`lessons:${orgId}:${threadId}`, 2_000, () => fetchChatLessons(orgId, threadId));
  },

  /** What a bot was taught, for its details, and how often it's corrected. */
  async loadBotLessons(botId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      setBotLessons(orgId, botId, { loading: false, page: mockLessons.page(state.lessons, botId) });
      return { ok: true };
    }
    const before = state.botLessons[botId]?.page;
    setBotLessons(orgId, botId, { loading: true, page: before });
    try {
      const page = toBotLessons(await lessonApi.ofBot(orgId, botId));
      setBotLessons(orgId, botId, { loading: false, page });
      putLessons(orgId, [...page.kept, ...page.gone]); // their cards may be on screen
      return { ok: true };
    } catch (error) {
      const result = failure(error);
      setBotLessons(orgId, botId, { loading: false, page: before, error: result.error });
      return result;
    }
  },

  /** Your answer on the card: keep it from the bot's next task on, or not. "remember" also puts back what was removed. */
  answerLesson: (lessonId: string, answer: LessonAnswer, threadId?: string): Promise<LessonResult> =>
    changeLesson(lessonId, (all, me, at) => mockLessons.answered(all, lessonId, answer, me, at), (orgId) => lessonApi.answer(orgId, lessonId, answer), threadId),

  rewordLesson: (lessonId: string, text: string): Promise<LessonResult> =>
    changeLesson(lessonId, (all, me, at) => mockLessons.reworded(all, lessonId, text, me, at), (orgId) => lessonApi.reword(orgId, lessonId, text)),

  /** The bot stops working this way. It can be put back for a while. */
  removeLesson: (lessonId: string, threadId?: string): Promise<LessonResult> =>
    changeLesson(lessonId, (all, me, at) => mockLessons.removed(all, lessonId, me, at), (orgId) => lessonApi.remove(orgId, lessonId), threadId),
};

/* ---------- Routines ----------
 * On the API a routine runs on its schedule in its creator's DM with the bot; the API says it was
 * created there ("Created a routine" card). MOCK: saved here, and the bot confirms in its chat.
 */

/** The API's words for a routine whose bot was removed. */
const ROUTINE_BOT_REMOVED = "Its bot was removed.";

/** The browser's time zone: a routine's schedule is read in its creator's. */
const browserTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

function withRoutine(routines: Routine[], saved: Routine): Routine[] {
  return routines.some((r) => r.id === saved.id) ? routines.map((r) => (r.id === saved.id ? saved : r)) : [...routines, saved];
}

function toApiRoutine(input: NewRoutineInput) {
  return {
    botId: input.botId, name: input.name, instructions: input.description, enabled: input.enabled,
    cron: input.cron ?? "", timezone: input.timezone ?? browserTimeZone(),
  };
}

const routineActions = {
  /** Saves a new routine. On the API it needs `cron`; its creator's DM gets a "Created a routine" card. */
  async createRoutine(input: NewRoutineInput): Promise<{ ok: true; routineId: string } | { ok: false; error: string }> {
    if (isDemoMode()) {
      const routineId = `r_${id()}`;
      set((st) => ({ ...st, routines: [...st.routines, { ...input, id: routineId, source: "edit" }] }));
      const thread = directChat(state.threads, input.botId);
      if (thread) {
        pushBotMessage(thread.id, input.botId, [
          { type: "routine-created", routineId, name: input.name },
          { type: "text", text: `Got it. I'll run “${input.name}” ${input.schedule.charAt(0).toLowerCase()}${input.schedule.slice(1)}.` },
        ]);
      }
      return { ok: true, routineId };
    }
    const orgId = state.org.id;
    try {
      const saved = toRoutine(await routineApi.create(orgId, toApiRoutine(input)));
      set((st) => (st.org.id === orgId ? { ...st, routines: withRoutine(st.routines, saved) } : st));
      return { ok: true, routineId: saved.id };
    } catch (error) {
      return failure(error);
    }
  },

  /** Edit a routine (its creator, owners and admins). */
  async updateRoutine(routineId: string, input: NewRoutineInput): Promise<ActionResult> {
    if (isDemoMode()) {
      set((st) => ({ ...st, routines: st.routines.map((r) => (r.id === routineId ? { ...r, ...input } : r)) }));
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      const saved = toRoutine(await routineApi.update(orgId, routineId, toApiRoutine(input)));
      set((st) => (st.org.id === orgId ? { ...st, routines: withRoutine(st.routines, saved) } : st));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Switch a routine on or off. Shown at once; put back if the API says no. */
  async toggleRoutine(routineId: string): Promise<ActionResult> {
    const before = state.routines.find((r) => r.id === routineId);
    if (!before) return { ok: false, error: "This routine doesn't exist." };
    set((st) => ({ ...st, routines: st.routines.map((r) => (r.id === routineId ? { ...r, enabled: !before.enabled } : r)) }));
    if (isDemoMode()) return { ok: true };
    const orgId = state.org.id;
    try {
      const saved = toRoutine(await routineApi.update(orgId, routineId, { enabled: !before.enabled }));
      set((st) => (st.org.id === orgId ? { ...st, routines: withRoutine(st.routines, saved) } : st));
      return { ok: true };
    } catch (error) {
      set((st) => (st.org.id === orgId ? { ...st, routines: withRoutine(st.routines, before) } : st));
      return failure(error);
    }
  },

  /** Fetch the list again: runs start and end elsewhere, and only open chats hear about it. */
  refreshRoutines(): Promise<void> {
    if (isDemoMode() || !state.org.id) return Promise.resolve();
    return loadRoutines(state.org.id);
  },

  /** Run it once now, without moving its schedule. On the API the run happens in its creator's DM. */
  async runRoutineNow(routineId: string): Promise<ActionResult> {
    if (isDemoMode()) {
      set((st) => ({ ...st, routines: st.routines.map((r) => (r.id === routineId ? { ...r, lastRunAt: now(), lastOutcome: "running" } : r)) }));
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      await routineApi.runNow(orgId, routineId);
    } catch (error) {
      return failure(error);
    }
    await loadRoutines(orgId);
    return { ok: true };
  },

  /** Remove a routine for good (its creator, owners and admins). */
  async deleteRoutine(routineId: string): Promise<ActionResult> {
    try {
      if (!isDemoMode()) await routineApi.remove(state.org.id, routineId);
    } catch (error) {
      return failure(error);
    }
    set((st) => ({ ...st, routines: st.routines.filter((r) => r.id !== routineId) }));
    return { ok: true };
  },
};

/* ---------- Offers (ADR 0065) ----------
 * You asked a bot for the same thing at the same time a few days running, so it offers to do it by itself. A yes makes
 * an ordinary routine. Only you see your offers, so an event only says that one was answered.
 */

function putOffers(orgId: string, changed: Offer[], loaded?: { threadId: string }) {
  const ids = new Set(changed.map((offer) => offer.id));
  set((st) => (st.org.id !== orgId ? st : {
    ...st,
    offers: [...st.offers.filter((offer) => !ids.has(offer.id)), ...changed],
    offersLoaded: loaded ? new Set([...st.offersLoaded, loaded.threadId]) : st.offersLoaded,
  }));
}

async function fetchChatOffers(orgId: string, threadId: string) {
  const listed = await offerApi.inChat(orgId, threadId).catch(() => null);
  if (listed) putOffers(orgId, listed.map(toOffer), { threadId });
}

/** One was answered on another device: its card says so, with the routine it made. */
async function offersChanged(orgId: string, threadId: string) {
  forgetLoad(`offers:${orgId}`);
  await Promise.all([fetchChatOffers(orgId, threadId), loadRoutines(orgId)]);
}

const offerActions = {
  /** What a chat's offer cards show. Each card asks as it appears; one request serves them all. */
  loadOffers(threadId: string): Promise<void> {
    const orgId = state.org.id;
    if (isDemoMode() || !orgId) return Promise.resolve();
    return loadOnce(`offers:${orgId}:${threadId}`, 2_000, () => fetchChatOffers(orgId, threadId));
  },

  /** Your answer. A yes makes a routine, as the card said or as you `changed` it first; it also takes back a no.
   * `threadId`: the chat whose card it was given on. */
  async answerOffer(offerId: string, answer: "yes" | "no", { changed, threadId }: { changed?: NewRoutineInput; threadId?: string } = {}): Promise<ActionResult> {
    const orgId = state.org.id;
    const offer = state.offers.find((each) => each.id === offerId);
    if (!offer) return { ok: false, error: "This offer isn't there any more." };
    if (isDemoMode()) {
      const { botId, name, words, cron, timezone } = offer;
      const made = answer === "no" ? undefined
        : await routineActions.createRoutine(changed ?? { botId, name, description: words, schedule: describeCron(cron), steps: [words], enabled: true, cron, timezone });
      if (made && !made.ok) return made;
      set((st) => ({ ...st, offers: mockOffers.answered(st.offers, offerId, now(), made?.routineId) }));
      return { ok: true };
    }
    try {
      const answered = toOffer(await offerApi.answer(orgId, offerId, { answer, ...(changed ? { routine: toApiRoutine(changed) } : {}) }));
      if (answer === "yes") await loadRoutines(orgId); // so that the card says when it runs, not that it's gone
      putOffers(orgId, [answered]);
      return { ok: true };
    } catch (error) {
      if (threadId) await fetchChatOffers(orgId, threadId); // you may have answered it on another device meanwhile
      return failure(error);
    }
  },
};

/** Whether bots can remember here, and if not, why (it can change with the memory key). The demo always can. */
async function loadMemoryStatus(): Promise<void> {
  if (isDemoMode()) return;
  const orgId = state.org.id;
  const status = await memoryApi.status(orgId).catch(() => null);
  set((st) => {
    if (st.org.id !== orgId) return st;
    return { ...st, memoryStatus: status ? toMemoryStatus(status) : { enabled: false, reason: "Couldn't check whether memory is on. Reload to try again." } };
  });
}

/* ---------- Who may check bots' work (Settings → Models & keys, ADR 0041) ---------- */

const toCheckers = (api: ApiCheckers): Checker[] =>
  api.checkers.map(({ reader, name, model, company, allowed, onMembersKeys }) => ({
    reader, company, allowed, ...(name ? { name } : {}), ...(model ? { model } : {}), ...(onMembersKeys ? { onMembersKeys } : {}),
  }));

const checkerActions = {
  async loadCheckers(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await orgApi.checkers(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, checkers: loaded ? { status: "ready", checkers: toCheckers(loaded) } : { ...st.checkers, status: "error" } };
    });
  },

  /** Let one AI company check bots' work, or stop it. Any answer ends the question on receipts. Owners and admins. */
  async answerChecker(reader: string, allowed: boolean): Promise<ActionResult> {
    const orgId = state.org.id;
    let checkers = state.checkers.checkers?.map((checker) => (checker.reader === reader ? { ...checker, allowed } : checker));
    if (!isDemoMode()) {
      try {
        checkers = toCheckers(await orgApi.answerChecker(orgId, reader, allowed));
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({
      ...withOrgChange(st, orgId, { checkersAnswered: true }),
      checkers: st.org.id === orgId ? { status: "ready", checkers } : st.checkers,
    }));
    return { ok: true };
  },
};

/* ---------- Undo (ADR 0051) ----------
 * The same row can be on a receipt and in "While you were away", so both change at once.
 * MOCK: everything can be undone.
 */

const undoActions = {
  /** Take back what a bot did, as far as nobody changed it since. Whoever may decide that chat's approvals may. */
  async undo(actionIds: string[]): Promise<{ ok: true; answer: UndoAnswer } | { ok: false; error: string }> {
    const orgId = state.org.id;
    let answer: UndoAnswer;
    if (isDemoMode()) {
      answer = { by: { id: state.currentUserId, name: "You" }, at: now(), results: actionIds.map((actionId) => ({ actionId, state: "undone", detail: null })) };
    } else {
      try {
        answer = toUndoAnswer(await undoApi.undo(orgId, actionIds));
      } catch (error) {
        return failure(error);
      }
    }
    const { report } = state.away;
    // A line can stand for more than one undo takes (100): what's left of it comes with a new report.
    const more = [...(report?.done ?? []), ...(report?.failed ?? [])].some((item) => item.actions.some((action) =>
      action.undo?.actionIds.some((actionId) => actionIds.includes(actionId)) && action.count > action.undo.actionIds.length + (action.undone?.count ?? 0)));
    set((st) => (st.org.id === orgId ? withUndone(st, answer) : st));
    if (more) void awayActions.loadAway({ force: true });
    return { ok: true, answer };
  },
};

function withUndone(st: State, answer: UndoAnswer): State {
  const report = st.away.report;
  const inItem = (item: AwayItem): AwayItem => ({ ...item, actions: item.actions.map((action) => afterUndo(action, answer)) });
  const inPart = (part: MessagePart): MessagePart => (part.type === "receipt" ? { ...part, rows: part.rows.map((row) => afterUndo(row, answer)) } : part);
  return {
    ...st,
    messages: st.messages.map((m) => (m.parts.some((p) => p.type === "receipt") ? { ...m, parts: m.parts.map(inPart) } : m)),
    away: report ? { ...st.away, report: { ...report, done: report.done.map(inItem), failed: report.failed.map(inItem) } } : st.away,
  };
}

/* ---------- LangSmith tracing (Settings → Models & keys, ADR 0023) ----------
 * The org's own LangSmith key, sent once: the store keeps only its last 4 characters.
 * MOCK: a key "works" unless it starts with "bad".
 */

function toTracing(api: ApiTracing): Tracing {
  return {
    provider: api.provider ?? undefined, keyHint: api.keyHint ?? undefined, region: api.region, project: api.project,
    workspaceId: api.workspaceId ?? undefined, enabled: api.enabled, hideContents: api.hideContents,
    checkedAt: api.checkedAt ?? undefined, projectUrl: api.projectUrl ?? undefined,
  };
}

const tracingActions = {
  async loadTracing(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await tracingApi.get(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, tracing: loaded ? { status: "ready", current: toTracing(loaded) } : { ...st.tracing, status: "error" } };
    });
  },

  /** Owners and admins. A new key is checked live with LangSmith first. */
  async saveTracing(input: TracingInput): Promise<ActionResult> {
    const apiKey = input.apiKey.trim();
    if (isDemoMode()) {
      if (apiKey.startsWith("bad")) return { ok: false, error: "LangSmith didn't accept that key." };
      const keyHint = apiKey ? apiKey.slice(-4) : state.tracing.current?.keyHint;
      const current: Tracing = { ...input, provider: "langsmith", apiKey: undefined, keyHint, workspaceId: input.workspaceId ?? undefined, checkedAt: now() } as Tracing;
      set((st) => ({ ...st, tracing: { status: "ready", current } }));
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      const saved = toTracing(await tracingApi.save(orgId, { ...input, apiKey }));
      set((st) => (st.org.id === orgId ? { ...st, tracing: { status: "ready", current: saved } } : st));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: forget the key; nothing more is traced. */
  async removeTracing(): Promise<ActionResult> {
    if (!isDemoMode()) {
      const orgId = state.org.id;
      try {
        await tracingApi.remove(orgId);
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({ ...st, tracing: { status: "ready", current: NO_TRACING } }));
    return { ok: true };
  },
};

/* ---------- Skills (ADR 0025) ----------
 * The organization's Skills library: know-how written once and given to any bots. Everyone sees it and
 * switches skills on for bots; owners and admins write, change, remove and import skills from skills.sh.
 * MOCK: the demo's library is in its seed; skills.sh needs the API.
 */

function withSkill(items: Skill[], saved: Skill): Skill[] {
  return items.some((s) => s.id === saved.id) ? items.map((s) => (s.id === saved.id ? saved : s)) : [...items, saved].sort((a, b) => a.name.localeCompare(b.name));
}

/** Each bot's skill saves on their way, so the next waits its turn (`setBotSkill`). */
const botSkillSaves = new Map<string, Promise<unknown>>();

/** The library with one skill switched on or off for one bot. */
function switchedFor(items: Skill[], botId: string, skillId: string, on: boolean): Skill[] {
  return items.map((s) => (s.id !== skillId ? s : { ...s, botIds: on ? [...new Set([...s.botIds, botId])] : s.botIds.filter((b) => b !== botId) }));
}

function setSkills(orgId: string, change: (items: Skill[]) => Skill[]) {
  set((st) => (st.org.id === orgId ? { ...st, skills: { ...st.skills, items: change(st.skills.items) } } : st));
}

const SKILLS_SH_IN_DEMO = "Searching skills.sh works when BotDesk is connected to its API, not in the demo.";

const skillActions = {
  /** The library, by name, with the bots each skill is on for. */
  async loadSkills(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const listed = await skillApi.list(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, skills: listed ? { status: "ready", items: listed.map(toSkill) } : { ...st.skills, status: "error" } };
    });
  },

  /** One skill with its instructions. */
  async loadSkill(skillId: string): Promise<{ ok: true; skill: SkillDetail } | { ok: false; error: string }> {
    if (isDemoMode()) {
      const skill = state.skills.items.find((s) => s.id === skillId);
      if (!skill) return { ok: false, error: "That skill isn't in your library." };
      return { ok: true, skill: { ...skill, instructions: (skill as Partial<SkillDetail>).instructions ?? "", otherFiles: (skill as Partial<SkillDetail>).otherFiles ?? [] } };
    }
    try {
      return { ok: true, skill: toSkillDetail(await skillApi.get(state.org.id, skillId)) };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: a new skill, written here. */
  async createSkill(input: SkillInput): Promise<{ ok: true; skillId: string } | { ok: false; error: string }> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      const name = input.name.trim();
      if (state.skills.items.some((s) => s.name === name)) return { ok: false, error: `Your library already has a skill called ${name}.` };
      const skill: SkillDetail = {
        id: `s_${id()}`, name, description: input.description.trim(), source: "custom", botIds: [], updatedAt: now(),
        files: [{ path: "SKILL.md", sizeBytes: new Blob([input.instructions]).size }], instructions: input.instructions.trim(), otherFiles: [],
      };
      setSkills(orgId, (items) => withSkill(items, skill));
      return { ok: true, skillId: skill.id };
    }
    try {
      const saved = toSkillDetail(await skillApi.create(orgId, input));
      setSkills(orgId, (items) => withSkill(items, toSkillListItem(saved)));
      return { ok: true, skillId: saved.id };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: change what it says. */
  async updateSkill(skillId: string, change: { description?: string; instructions?: string }): Promise<{ ok: true; skill: SkillDetail } | { ok: false; error: string }> {
    const orgId = state.org.id;
    if (isDemoMode()) {
      const skill = state.skills.items.find((s) => s.id === skillId) as SkillDetail | undefined;
      if (!skill) return { ok: false, error: "That skill isn't in your library." };
      const saved: SkillDetail = { ...skill, ...change, updatedAt: now() };
      setSkills(orgId, (items) => withSkill(items, saved));
      return { ok: true, skill: saved };
    }
    try {
      const saved = toSkillDetail(await skillApi.update(orgId, skillId, change));
      setSkills(orgId, (items) => withSkill(items, toSkillListItem(saved)));
      return { ok: true, skill: saved };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: out of the library, and off every bot that had it. */
  async removeSkill(skillId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (!isDemoMode()) {
      try {
        await skillApi.remove(orgId, skillId);
      } catch (error) {
        return failure(error);
      }
    }
    setSkills(orgId, (items) => items.filter((s) => s.id !== skillId));
    return { ok: true };
  },

  /** Any member: switch one skill on or off for one bot. Shown at once; put back if the API refuses. */
  async setBotSkill(botId: string, skillId: string, on: boolean): Promise<ActionResult> {
    const orgId = state.org.id;
    setSkills(orgId, (items) => switchedFor(items, botId, skillId, on));
    if (isDemoMode()) return { ok: true };
    // One save per bot at a time, each sending the bot's skills as they are when it goes: quick
    // switches never overtake each other, and the last save holds every one of them.
    const save = () => skillApi.setOfBot(orgId, botId, state.skills.items.filter((s) => s.botIds.includes(botId)).map((s) => s.id));
    const saving = (botSkillSaves.get(botId) ?? Promise.resolve()).catch(() => undefined).then(save);
    botSkillSaves.set(botId, saving);
    try {
      await saving;
      return { ok: true };
    } catch (error) {
      setSkills(orgId, (items) => switchedFor(items, botId, skillId, !on)); // only this switch goes back
      return failure(error);
    } finally {
      if (botSkillSaves.get(botId) === saving) botSkillSaves.delete(botId);
    }
  },

  /** Owners and admins: skills.sh's search. */
  async searchSkillsSh(query: string): Promise<{ ok: true; items: FoundSkill[] } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: SKILLS_SH_IN_DEMO };
    try {
      return { ok: true, items: await skillApi.search(state.org.id, query) };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: every file of a skills.sh skill, before it's imported. */
  async previewSkillsSh(ref: string): Promise<{ ok: true; preview: SkillPreview } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: SKILLS_SH_IN_DEMO };
    try {
      return { ok: true, preview: toSkillPreview(await skillApi.preview(state.org.id, ref)) };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: import it as previewed (refused if it changed on skills.sh since). */
  async importSkillsSh(ref: string, hash: string): Promise<{ ok: true; skillId: string } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: SKILLS_SH_IN_DEMO };
    const orgId = state.org.id;
    try {
      const saved = toSkillDetail(await skillApi.import(orgId, ref, hash));
      setSkills(orgId, (items) => withSkill(items, toSkillListItem(saved)));
      return { ok: true, skillId: saved.id };
    } catch (error) {
      return failure(error);
    }
  },
};

/* ---------- Webhooks (ADR 0027) ----------
 * A bot's secret URLs other apps post events to. Owners and admins change them; a URL is only in the
 * answer that made or renewed it, so the actions hand it back and nothing keeps it. MOCK: needs the API.
 */

const WEBHOOKS_IN_DEMO = "Webhooks work when BotDesk is connected to its API, not in the demo.";

function setWebhooks(orgId: string, botId: string, change: (items: Webhook[]) => Webhook[]) {
  set((st) => {
    if (st.org.id !== orgId) return st;
    const list = st.webhooks[botId] ?? { status: "ready" as const, items: [] };
    return { ...st, webhooks: { ...st.webhooks, [botId]: { ...list, items: change(list.items) } } };
  });
}

const webhookActions = {
  async loadWebhooks(botId: string): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    set((st) => ({ ...st, webhooks: { ...st.webhooks, [botId]: { status: "loading", items: st.webhooks[botId]?.items ?? [] } } }));
    const listed = await webhookApi.list(orgId, botId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      const items = listed ? listed.map(toWebhook) : (st.webhooks[botId]?.items ?? []);
      return { ...st, webhooks: { ...st.webhooks, [botId]: { status: listed ? "ready" : "error", items } } };
    });
  },

  /** Owners and admins. The URL comes back this once. */
  async createWebhook(botId: string, input: { name: string; instructions: string }): Promise<{ ok: true; webhook: Webhook; url: string } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: WEBHOOKS_IN_DEMO };
    const orgId = state.org.id;
    try {
      const made = await webhookApi.create(orgId, botId, input);
      const webhook = toWebhook(made);
      setWebhooks(orgId, botId, (items) => [...items, webhook]);
      return { ok: true, webhook, url: made.url };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: rename it, change its instructions, or switch it off or on. */
  async updateWebhook(botId: string, webhookId: string, change: { name?: string; instructions?: string; enabled?: boolean }): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: WEBHOOKS_IN_DEMO };
    const orgId = state.org.id;
    try {
      const saved = toWebhook(await webhookApi.update(orgId, botId, webhookId, change));
      setWebhooks(orgId, botId, (items) => items.map((w) => (w.id === webhookId ? saved : w)));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: a new URL; the old one stops working at once. */
  async newWebhookUrl(botId: string, webhookId: string): Promise<{ ok: true; url: string } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: WEBHOOKS_IN_DEMO };
    const orgId = state.org.id;
    try {
      const renewed = await webhookApi.newUrl(orgId, botId, webhookId);
      const saved = toWebhook(renewed);
      setWebhooks(orgId, botId, (items) => items.map((w) => (w.id === webhookId ? saved : w)));
      return { ok: true, url: renewed.url };
    } catch (error) {
      return failure(error);
    }
  },

  async removeWebhook(botId: string, webhookId: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: WEBHOOKS_IN_DEMO };
    const orgId = state.org.id;
    try {
      await webhookApi.remove(orgId, botId, webhookId);
      setWebhooks(orgId, botId, (items) => items.filter((w) => w.id !== webhookId));
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },
};

/** A skill as the library lists it: without its instructions. */
function toSkillListItem({ id, name, description, source, sourceRef, files, botIds, updatedAt }: SkillDetail): Skill {
  return { id, name, description, source, ...(sourceRef ? { sourceRef } : {}), files, botIds, updatedAt };
}

/* ---------- The memory key (Settings → Memory) ----------
 * An OpenAI or Gemini key the org's memory uses instead of the server's. Sent once and never kept:
 * the store holds only its last 4 characters. MOCK: a key "works" unless it starts with "bad".
 */

const memoryKeyActions = {
  /** The org's memory key, if it has one. The demo's is in its seed. */
  async loadMemoryKey(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const loaded = await memoryApi.key(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st;
      return { ...st, memoryKey: loaded ? { status: "ready", current: toMemoryKey(loaded) } : { ...st.memoryKey, status: "error" } };
    });
  },

  /** Owners and admins. The API checks the key live first; whether memory is on can change, so its status loads again. */
  async saveMemoryKey(provider: MemoryKeyProvider, apiKey: string): Promise<ActionResult> {
    const key = apiKey.trim();
    if (isDemoMode()) {
      if (key.startsWith("bad")) return { ok: false, error: "That key didn't work: 401 Unauthorized." };
      set((st) => ({ ...st, memoryKey: { status: "ready", current: { provider, keyHint: key.slice(-4), checkedAt: now() } } }));
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      const saved = toMemoryKey(await memoryApi.saveKey(orgId, { provider, apiKey: key }));
      set((st) => (st.org.id === orgId ? { ...st, memoryKey: { status: "ready", current: saved } } : st));
    } catch (error) {
      return failure(error);
    }
    await loadMemoryStatus();
    return { ok: true };
  },

  /** Owners and admins. Memory goes back to the server's key, if it has one, so its status loads again. */
  async removeMemoryKey(): Promise<ActionResult> {
    if (isDemoMode()) {
      set((st) => ({ ...st, memoryKey: { status: "ready", current: {} } }));
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      await memoryApi.removeKey(orgId);
    } catch (error) {
      return failure(error);
    }
    set((st) => (st.org.id === orgId ? { ...st, memoryKey: { status: "ready", current: {} } } : st));
    await loadMemoryStatus();
    return { ok: true };
  },
};

export const actions = {
  ...authActions,
  ...orgActions,
  ...chatActions,
  ...approvalActions,
  ...awayActions,
  ...pushActions,
  ...slackActions,
  ...modelActions,
  ...usageActions,
  ...fileActions,
  ...browserActions,
  ...computerActions,
  ...voiceActions,
  ...checkerActions,
  ...undoActions,
  ...tracingActions,
  ...memoryKeyActions,
  ...desktopActions,
  ...skillActions,
  ...webhookActions,

  /**
   * Sends your message, with files you uploaded for it (`uploadFile`: in a DM to its bot, in a group
   * to the shared folder). Bots reply in a moment (ADR 0009): in a DM its bot, or the other bots you
   * @mention as guests; in a group the bots you @mention, or else its lead. While a bot is working,
   * `delivery` "now" has it read the message at its next step (ADR 0022); otherwise it waits its turn.
   */
  sendMessage(threadId: string, text: string, attachments: BotFile[] = [], delivery?: Delivery) {
    const s = state;
    const mentions = parseMentions(text, s.bots, s.users);
    if (!isDemoMode()) return void sendApiMessage(threadId, text, mentions, attachments, delivery);

    const msg: Message = {
      id: id(),
      threadId,
      author: { type: "user", id: s.currentUserId },
      parts: messageParts(text, attachments),
      createdAt: now(),
      mentions,
    };
    set((st) => ({
      ...st,
      messages: [...st.messages, msg],
      threads: st.threads.map((t) =>
        t.id === threadId ? { ...t, lastMessageAt: msg.createdAt, lastMessagePreview: previewOf(msg.parts) } : t,
      ),
    }));

    startWaitingDemo(threadId); // so your message waits behind the reply that waits
    // MOCK: the same rules as the API (lib/mention-routing.ts mirrors services/mention_routing.py).
    const thread = s.threads.find((t) => t.id === threadId);
    if (!thread) return;
    // A direct command (/new) is done by BotDesk itself: no bot replies, as on the API.
    if (parseSlashCommand(text, s.slashCommands)?.command.kind === "direct") return;
    const routing = routeMessage(mockChatBots(s, thread), text, { orgBots: s.bots, hopLimit: HOP_LIMIT });
    // Files alone: the fake reply quotes their names instead of the (empty) text.
    queueMockReplies(threadId, msg.id, routing.replies, text || attachments.map((f) => fileNameOf(f.path)).join(", "));
  },

  /** Marks the question answered. On the API the answer is also sent as your message, so the bot gets it. */
  answerQuestion(messageId: string, answer: string) {
    const threadId = state.messages.find((m) => m.id === messageId)?.threadId;
    set((st) => ({
      ...st,
      messages: st.messages.map((m) =>
        m.id === messageId
          ? { ...m, parts: m.parts.map((p) => (p.type === "question" ? { ...p, answered: answer } : p)) }
          : m,
      ),
    }));
    if (threadId && !isDemoMode()) actions.sendMessage(threadId, answer);
  },

  /** You've seen this chat: its count drops to 0 here and, on the API, for your other devices too. */
  markRead(threadId: string) {
    readAt.set(threadId, tick());
    set((st) => ({ ...st, threads: st.threads.map((t) => (t.id === threadId && t.unread !== 0 ? { ...t, unread: 0 } : t)) }));
    if (!isDemoMode() && state.authStatus === "signed-in") void threadApi.markRead(state.org.id, threadId).catch(() => {});
  },

  updateBot(botId: string, patch: Partial<Bot>) {
    set((st) => ({ ...st, bots: st.bots.map((b) => (b.id === botId ? { ...b, ...patch } : b)) }));
  },

  ...followUpActions,
  ...lessonActions,
  ...offerActions,
  ...routineActions,

  /* ---------- Memory ----------
   * On the API, a bot's memories are loaded (or searched) one bot at a time into `memoryLists`.
   * MOCK: `memories` holds every bot's, and each change re-reads the open lists from it.
   */

  /** Whether bots can remember on this server, and if not, why. The demo always can. */
  loadMemoryStatus,

  /** A bot's memories, newest first; with a query, the closest matches (on the API) or the ones that contain it (mock). */
  async loadMemories(botId: string, query = "") {
    if (isDemoMode()) return void setMemoryList(botId, { status: "ready", query, items: mockMemoriesOf(state.memories, botId, query) });
    const orgId = state.org.id;
    const request = (memoryRequests.get(botId) ?? 0) + 1;
    memoryRequests.set(botId, request);
    const current = () => memoryRequests.get(botId) === request && state.org.id === orgId; // a newer search wins
    setMemoryList(botId, { status: "loading", query, items: state.memoryLists[botId]?.items ?? [] });
    try {
      const items = (await memoryApi.list(orgId, botId, query)).map((m) => toMemory(m, botId));
      if (current()) setMemoryList(botId, { status: "ready", query, items });
    } catch (error) {
      if (current()) setMemoryList(botId, { status: "error", query, items: [], error: failure(error).error });
    }
  },

  /** Forget one memory. Members may forget only what the bot learned in their own DM. */
  async forgetMemory(botId: string, memoryId: string): Promise<ActionResult> {
    if (!isDemoMode()) {
      try {
        await memoryApi.forget(state.org.id, botId, memoryId);
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({ ...st, memories: st.memories.filter((m) => m.id !== memoryId) }));
    updateMemoryList(botId, (items) => items.filter((m) => m.id !== memoryId));
    supersedeMemoryLoads(botId);
    return { ok: true };
  },

  /** Put right something a bot remembers wrongly. Same rules as forgetting. */
  async correctMemory(botId: string, memoryId: string, text: string): Promise<ActionResult> {
    let saved: MemoryItem | undefined;
    if (isDemoMode()) {
      const found = state.memories.find((m) => m.id === memoryId);
      if (found) saved = { ...found, text, updatedAt: now() };
    } else {
      try {
        saved = toMemory(await memoryApi.correct(state.org.id, botId, memoryId, text), botId);
      } catch (error) {
        return failure(error);
      }
    }
    if (!saved) return { ok: false, error: "That memory is already gone." };
    const corrected = saved;
    set((st) => ({ ...st, memories: st.memories.map((m) => (m.id === memoryId ? corrected : m)) }));
    updateMemoryList(botId, (items) => items.map((m) => (m.id === memoryId ? corrected : m)));
    supersedeMemoryLoads(botId);
    return { ok: true };
  },

  /** The bot forgets everything it learned, in every chat. Owners and admins only. */
  async forgetAllMemories(botId: string): Promise<ActionResult> {
    if (!isDemoMode()) {
      try {
        await memoryApi.forgetAll(state.org.id, botId);
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({ ...st, memories: st.memories.filter((m) => m.botId !== botId) }));
    updateMemoryList(botId, () => []);
    supersedeMemoryLoads(botId);
    return { ok: true };
  },

  /**
   * Creates a bot and its DM, and returns the DM's id so the screen can open it.
   * MOCK: the bot speaks first, so the chat never opens empty.
   */
  async createBot(input: NewBotInput): Promise<ActionResult & { threadId?: string }> {
    if (isDemoMode()) return { ok: true, threadId: createMockBot(input) };
    const orgId = state.org.id;
    try {
      return await openNewBot(orgId, toBot(await botApi.create(orgId, toApiBot(input))));
    } catch (error) {
      return failure(error);
    }
  },

  /** The marketplace again, after it failed to load (API). The demo has its own. */
  /** The slash commands for the chat box, read once per organization (the demo has its own). */
  async loadSlashCommands(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const listed = await loadOnce(`slash-commands:${orgId}`, 300_000, () => slashCommandApi.list(orgId)).catch(() => null);
    if (listed) set((st) => (st.org.id !== orgId ? st : { ...st, slashCommands: listed }));
  },

  async loadTemplates(): Promise<void> {
    if (!isDemoMode() && state.authStatus === "signed-in") await loadTemplates();
  },

  /**
   * Hire a ready-made bot from the marketplace and open its DM. On the API, the API makes it from
   * its own catalogue: the template's instructions and Tools, the instance's default model, and the
   * template's security level or the org's default, whichever is stricter. The demo does the same.
   * So it can start at once, it gets the account you already connected for its app, or a local agent
   * that's ready on your computer, and a good first message waits in its chat's message box. `uses`: the
   * accounts it got; `problem`: why it didn't get one (it's on the team either way).
   */
  async createBotFromTemplate(templateId: string): Promise<ActionResult & { threadId?: string; uses?: string[]; problem?: string }> {
    const t = state.templates.items.find((x) => x.id === templateId);
    if (!t) return { ok: false, error: "That bot isn't in the marketplace any more." };
    const localModel = t.needsLocalAgent ? state.models.find((m) => isLocalModel(m.id))?.id : undefined;
    if (isDemoMode()) {
      const made = await actions.createBot({
        name: t.name, role: t.role, description: t.description, avatarColor: t.avatarColor, instructions: t.instructions,
        modelId: localModel ?? "m_claude", securityLevel: strictestLevel(t.securityLevel, state.org.defaultSecurityLevel), computerMode: "own",
        monthlyBudgetUsd: HIRED_BUDGET_USD,
      });
      if (made.threadId) saveDraft(made.threadId, t.firstMessage);
      return made;
    }
    const orgId = state.org.id;
    try {
      const bot = toBot(await templateApi.hire(orgId, t.id));
      const opened = await openNewBot(orgId, bot);
      if (opened.threadId) saveDraft(opened.threadId, t.firstMessage);
      const [given, model] = await Promise.all([
        Promise.all(t.plugins.map((pluginId) => workThroughMyAccount(bot.id, pluginId))),
        localModel ? actions.editBot(bot.id, { modelId: localModel }) : undefined,
      ]);
      const uses = given.flatMap((g) => (g.account ? [g.account] : []));
      return {
        ...opened,
        uses: uses.length > 0 ? uses : undefined,
        problem: given.find((g) => g.error)?.error ?? (model && !model.ok ? model.error : undefined),
      };
    } catch (error) {
      return failure(error);
    }
  },

  /** Change a bot's profile, model, limits or instructions. */
  async editBot(botId: string, patch: Partial<NewBotInput>): Promise<ActionResult> {
    if (isDemoMode()) {
      if (patch.computer === "cloud" && !state.computerProvider.current?.provider) return { ok: false, error: NO_COMPUTER_PROVIDER };
      actions.updateBot(botId, patch);
      return { ok: true };
    }
    try {
      const saved = toBot(await botApi.update(state.org.id, botId, toApiBot(patch)));
      set((st) => {
        // The saved bot comes without what it spent this month (that's the usage report's): keep it.
        const bots = st.bots.map((b) =>
          b.id === botId
            ? { ...saved, status: b.status, statusText: b.statusText, spentThisMonthUsd: st.spentByBot[botId] ?? b.spentThisMonthUsd }
            : b,
        );
        return { ...st, bots, threads: st.threads.map((t) => withBotName(t, bots)) };
      });
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Remove a bot (owners and admins), with its DM and anything waiting on it. */
  async removeBot(botId: string): Promise<ActionResult> {
    try {
      if (!isDemoMode()) await botApi.remove(state.org.id, botId);
    } catch (error) {
      return failure(error);
    }
    set((st) => {
      // It leaves its groups too; a group with no bots left has no one to talk to, so it goes.
      const threads = st.threads
        .filter((t) => !(t.kind === "dm" && t.botId === botId))
        .map((t) => ({ ...t, participants: t.participants.filter((p) => !(p.type === "bot" && p.id === botId)) }))
        .filter((t) => t.participants.some((p) => p.type === "bot"));
      const kept = new Set(threads.map((t) => t.id));
      // Its DM is gone on the API too: a chat list already on its way mustn't bring it back.
      st.threads.forEach((t) => !kept.has(t.id) && removedAt.set(t.id, tick()));
      return {
        ...st,
        bots: st.bots.filter((b) => b.id !== botId),
        threads,
        messages: st.messages.filter((m) => kept.has(m.threadId)),
        runs: st.runs.filter((r) => kept.has(r.threadId) && r.botId !== botId),
        approvals: st.approvals.filter((a) => a.botId !== botId),
        followUps: st.followUps.filter((f) => f.botId !== botId),
        lessons: st.lessons.filter((lesson) => lesson.botId !== botId),
        offers: st.offers.filter((offer) => offer.botId !== botId),
        // On the API its routines stay, switched off, saying why (the demo just drops them).
        routines: isDemoMode()
          ? st.routines.filter((r) => r.botId !== botId)
          : st.routines.map((r) => (r.botId === botId ? { ...r, botId: "", enabled: false, nextRunAt: undefined, disabledReason: ROUTINE_BOT_REMOVED } : r)),
      };
    });
    return { ok: true };
  },

  /** Change your name or @handle. */
  async updateCurrentUser(patch: Partial<Pick<User, "name" | "handle">>): Promise<ActionResult> {
    let saved = patch;
    if (!isDemoMode()) {
      try {
        const { user } = await authApi.updateProfile(patch);
        saved = { name: user.name, handle: user.handle };
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => ({ ...st, users: st.users.map((u) => (u.id === st.currentUserId ? { ...u, ...saved } : u)) }));
    return { ok: true };
  },

  /** Needs your current password. On the API, your other devices are signed out. */
  async changePassword(currentPassword: string, newPassword: string): Promise<ActionResult> {
    if (isDemoMode()) {
      const email = state.users.find((u) => u.id === state.currentUserId)?.email ?? "";
      if (state.passwords[email] !== currentPassword) return { ok: false, error: "Your current password isn't right." };
      if (newPassword.length < 8) return { ok: false, error: "Use at least 8 characters for your password." };
      set((st) => ({ ...st, passwords: { ...st.passwords, [email]: newPassword } }));
      return { ok: true };
    }
    try {
      await authApi.changePassword(currentPassword, newPassword);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** MOCK: connecting an app (OAuth for Gmail, a URL for MCP) succeeds at once. */
  connectApp(connectorId: string, account: string) {
    set((st) => ({
      ...st,
      connections: [...st.connections, { id: `c_${id()}`, connectorId, account, owner: "user", status: "connected", connectedAt: now() }],
    }));
  },

  /** The plugins the server loaded, for Connect apps. The demo has none to load. */
  async loadPlugins(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const items = await pluginApi.list(orgId).catch(() => null);
    set((st) => {
      if (st.org.id !== orgId) return st; // switched org while loading
      return { ...st, plugins: items ? { status: "ready", items } : { ...st.plugins, status: "error" } };
    });
  },

  disconnectApp(connectionId: string) {
    set((st) => ({ ...st, connections: st.connections.filter((c) => c.id !== connectionId) }));
  },

  /** Connect apps on the API: the server's connectors and the accounts you may see, together. */
  async loadConnections(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const [connectors, accounts] = await Promise.all([
      connectionApi.connectors(orgId).catch(() => null),
      connectionApi.list(orgId).catch(() => null),
    ]);
    set((st) => {
      if (st.org.id !== orgId) return st; // switched org while loading
      return {
        ...st,
        serverConnectors: connectors ? { status: "ready", items: connectors } : { ...st.serverConnectors, status: "error" },
        accounts: accounts ? { status: "ready", items: accounts.map(toAccountConnection) } : { ...st.accounts, status: "error" },
      };
    });
  },

  /**
   * Sign in with the provider (OAuth): the API gives the provider's page, and the whole tab goes
   * there. It comes back to /apps/callback, which then goes back to `returnTo`: the page you
   * pressed Connect on, unless said otherwise. Reconnecting is the same, with the same owner.
   */
  async startOAuth(connectorId: string, owner: ConnectionOwner, access?: string, returnTo = browser.here()): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "Signing in to apps works once botdesk is connected to its API." };
    try {
      const { authorizeUrl } = await connectionApi.startOAuth(state.org.id, { connectorId, ...ownerFields(owner), ...(access ? { access } : {}) });
      rememberOAuthReturn(returnTo);
      browser.leaveFor(authorizeUrl);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Connect an account with an API key. The key is sent once and never kept here. */
  async connectApiKey(connectorId: string, owner: ConnectionOwner, accountLabel: string, apiKey: string): Promise<ActionResult & { account?: AccountConnection }> {
    if (isDemoMode()) return { ok: false, error: "Connecting with a key works once botdesk is connected to its API." };
    const orgId = state.org.id;
    try {
      const saved = toAccountConnection(await connectionApi.connectApiKey(orgId, { connectorId, ...ownerFields(owner), accountLabel, apiKey }));
      set((st) => (st.org.id !== orgId ? st : { ...st, accounts: { ...st.accounts, items: [...st.accounts.items.filter((c) => c.id !== saved.id), saved] } }));
      return { ok: true, account: saved };
    } catch (error) {
      return failure(error);
    }
  },

  /** Disconnect an account: the API forgets its credential and revokes it at the provider. */
  async disconnectConnection(connectionId: string): Promise<ActionResult> {
    if (!isDemoMode()) {
      try {
        await connectionApi.disconnect(state.org.id, connectionId);
      } catch (error) {
        return failure(error);
      }
    }
    const revoked = (c: AccountConnection): AccountConnection => (c.id === connectionId ? { ...c, status: "revoked" } : c);
    set((st) => ({
      ...st,
      accounts: { ...st.accounts, items: st.accounts.items.map(revoked) },
      // A disconnected account leaves every bot that used it.
      botTools: Object.fromEntries(
        Object.entries(st.botTools).map(([botId, tools]) => [
          botId,
          { ...tools, plugins: tools.plugins.map((p) => (p.connectionId === connectionId ? { ...p, connectionId: null } : p)) },
        ]),
      ),
    }));
    return { ok: true };
  },

  /** Connect apps: the organization's MCP servers. The demo has none (it can't add any). */
  async loadMcpServers(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const servers = await mcpApi.list(orgId).catch(() => null);
    set((st) =>
      st.org.id !== orgId ? st
      : { ...st, mcpServers: servers ? { status: "ready", items: servers.map(toMcpServer) } : { ...st.mcpServers, status: "error" } },
    );
  },

  /**
   * Owners and admins: add an MCP server. The API connects and lists its tools before saving;
   * none is offered to bots until they're reviewed (`serverId` → /apps/mcp/[serverId]). A server
   * that wants a sign-in sends the tab to its sign-in page (`signingIn`), back on /apps/callback.
   */
  async addMcpServer(input: McpServerInput): Promise<{ ok: true; serverId: string; signingIn: boolean } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: false, error: "Adding MCP servers works once botdesk is connected to its API." };
    const orgId = state.org.id;
    try {
      const added = await mcpApi.add(orgId, input);
      const saved = toMcpServer(added);
      // Bots' Tools tabs now have one more plugin: they load again when next opened.
      set((st) => (st.org.id !== orgId ? st : { ...st, mcpServers: { status: "ready", items: [...st.mcpServers.items, saved] }, botTools: {} }));
      if (added.authorizeUrl) browser.leaveFor(added.authorizeUrl);
      return { ok: true, serverId: saved.id, signingIn: Boolean(added.authorizeUrl) };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: list the server's tools again. Changed and new ones wait for the review. */
  async refreshMcpServer(serverId: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "MCP servers work once botdesk is connected to its API." };
    const orgId = state.org.id;
    try {
      const saved = toMcpServer(await mcpApi.refresh(orgId, serverId));
      set((st) =>
        st.org.id !== orgId ? st
        : { ...st, mcpServers: { ...st.mcpServers, items: st.mcpServers.items.map((s) => (s.id === serverId ? saved : s)) }, botTools: {} },
      );
      return saved.status === "unreachable" ? { ok: false, error: saved.statusReason ?? "Couldn't reach the server." } : { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: approve tools as they are now, on or off for bots, at these risks, and whether the server only works in its own app (Review tools). */
  async reviewMcpTools(serverId: string, toolsHash: string, tools: McpToolChoice[], ownAppOnly: boolean): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "MCP servers work once botdesk is connected to its API." };
    const orgId = state.org.id;
    try {
      const saved = toMcpServer(await mcpApi.reviewTools(orgId, serverId, { toolsHash, tools, ownAppOnly }));
      set((st) =>
        st.org.id !== orgId ? st
        : { ...st, mcpServers: { ...st.mcpServers, items: st.mcpServers.items.map((s) => (s.id === serverId ? saved : s)) }, botTools: {} },
      );
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: sign in to an OAuth MCP server again (Reconnect). The tab leaves for its sign-in page. */
  async signInMcpServer(serverId: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "MCP servers work once botdesk is connected to its API." };
    try {
      const { authorizeUrl } = await mcpApi.signIn(state.org.id, serverId);
      browser.leaveFor(authorizeUrl);
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: remove the server; every bot loses its tools. */
  async removeMcpServer(serverId: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "MCP servers work once botdesk is connected to its API." };
    const orgId = state.org.id;
    try {
      await mcpApi.remove(orgId, serverId);
    } catch (error) {
      return failure(error);
    }
    set((st) => (st.org.id !== orgId ? st : { ...st, mcpServers: { ...st.mcpServers, items: st.mcpServers.items.filter((s) => s.id !== serverId) }, botTools: {} }));
    return { ok: true };
  },

  /** The apps connected by their API, for Connect apps and for a chat that names one. */
  async loadOwnApis(): Promise<void> {
    if (isDemoMode()) return;
    const orgId = state.org.id;
    const items = await ownApiApi.list(orgId).catch(() => null);
    set((st) =>
      st.org.id !== orgId ? st
      : { ...st, ownApis: items ? { status: "ready", items: items.map(toOwnApi) } : { ...st.ownApis, status: "error" } },
    );
  },

  /** Owners and admins: connect an app by its API, or change one (`apiId`). Its key is sent once and never kept here. */
  async saveOwnApi(input: OwnApiInput, apiId?: string): Promise<{ ok: true; api: OwnApi } | { ok: false; error: string }> {
    const orgId = state.org.id;
    try {
      const saved = isDemoMode() ? mockOwnApi(input, apiId) : toOwnApi(await (apiId ? ownApiApi.change(orgId, apiId, input) : ownApiApi.add(orgId, input)));
      // Bots' Tools tabs now have one more app, or its new name: they load again when next opened.
      set((st) => (st.org.id !== orgId ? st : { ...st, ownApis: { status: "ready", items: withOwnApi(st.ownApis.items, saved) }, botTools: isDemoMode() ? withPlugin(st.botTools, saved) : {} }));
      return { ok: true, api: saved };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: ask the app once, before saving. Saves nothing. */
  async testOwnApi(input: OwnApiInput, path: string, apiId?: string): Promise<{ ok: true; test: OwnApiTest } | { ok: false; error: string }> {
    if (isDemoMode()) return { ok: true, test: { outcome: "answered", message: "It answered (200)." } };
    try {
      const { outcome, message } = await ownApiApi.test(state.org.id, { ...input, ...(apiId ? { apiId } : {}), ...(path ? { path } : {}) });
      return { ok: true, test: { outcome, message } };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: read its documentation again. */
  async refreshOwnApi(apiId: string): Promise<ActionResult> {
    if (isDemoMode()) return { ok: true };
    const orgId = state.org.id;
    try {
      const saved = toOwnApi(await ownApiApi.refresh(orgId, apiId));
      set((st) => (st.org.id !== orgId ? st : { ...st, ownApis: { ...st.ownApis, items: withOwnApi(st.ownApis.items, saved) }, botTools: {} }));
      return saved.docsProblem ? { ok: false, error: `Couldn't read its documentation. ${saved.docsProblem}` } : { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Owners and admins: remove it with its key; every bot loses it. */
  async removeOwnApi(apiId: string): Promise<ActionResult> {
    const orgId = state.org.id;
    if (!isDemoMode()) {
      try {
        await ownApiApi.remove(orgId, apiId);
      } catch (error) {
        return failure(error);
      }
    }
    set((st) => (st.org.id !== orgId ? st : { ...st, ownApis: { ...st.ownApis, items: st.ownApis.items.filter((a) => a.id !== apiId) }, botTools: withoutPlugin(st.botTools, st.ownApis.items.find((a) => a.id === apiId)?.pluginId) }));
    return { ok: true };
  },

  /** A bot's Tools tab. MOCK in the demo: every bot starts with the demo tools on. */
  async loadBotTools(botId: string): Promise<void> {
    if (isDemoMode()) {
      if (!state.botTools[botId]) setBotTools(botId, { status: "ready", plugins: [...mock.botToolPlugins, ...state.ownApis.items.map(mock.ownApiPlugin)] });
      if (state.accounts.items.length === 0) set((st) => ({ ...st, accounts: { status: "ready", items: mock.accountConnections } }));
      return;
    }
    const orgId = state.org.id;
    if (!state.botTools[botId]) setBotTools(botId, { status: "loading", plugins: [] });
    const [tools, accounts] = await Promise.all([
      connectionApi.botTools(orgId, botId).catch(() => null),
      connectionApi.list(orgId).catch(() => null),
    ]);
    if (state.org.id !== orgId) return;
    setBotTools(botId, tools ? { status: "ready", plugins: tools.plugins } : { status: "error", plugins: state.botTools[botId]?.plugins ?? [] });
    if (accounts) set((st) => ({ ...st, accounts: { status: "ready", items: accounts.map(toAccountConnection) } }));
  },

  /** Every bot's Tools at once, to ask which of them may use an app. One that doesn't load is left out. */
  async loadToolsOfBots(): Promise<void> {
    const botIds = state.bots.map((b) => b.id);
    if (isDemoMode()) return void (await Promise.all(botIds.map((id) => actions.loadBotTools(id))));
    const orgId = state.org.id;
    const loaded = await Promise.all(botIds.map((id) => connectionApi.botTools(orgId, id).catch(() => null)));
    if (state.org.id !== orgId) return;
    const tools = Object.fromEntries(loaded.flatMap((t, i) => (t ? [[botIds[i], { status: "ready" as const, plugins: t.plugins }]] : [])));
    set((st) => ({ ...st, botTools: { ...st.botTools, ...tools } }));
  },

  /** Turn plugins on or off for a bot, or change the account one works through. */
  async setBotTools(botId: string, changes: BotToolChange[]): Promise<ActionResult> {
    if (isDemoMode()) {
      const current = state.botTools[botId]?.plugins ?? mock.botToolPlugins;
      const plugins = current.map((p) => {
        const change = changes.find((c) => c.pluginId === p.pluginId);
        return change ? { ...p, enabled: change.enabled, connectionId: change.connectionId } : p;
      });
      setBotTools(botId, { status: "ready", plugins });
      return { ok: true };
    }
    const orgId = state.org.id;
    try {
      const saved = await connectionApi.setBotTools(orgId, botId, changes);
      if (state.org.id === orgId) setBotTools(botId, { status: "ready", plugins: saved.plugins });
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Switch a plugin's trigger on (its events come to your DM with the bot) or off. API mode only. */
  async setBotTrigger(botId: string, pluginId: string, trigger: string, enabled: boolean): Promise<ActionResult> {
    if (isDemoMode()) return { ok: false, error: "Triggers work once botdesk is connected to its API." };
    const orgId = state.org.id;
    try {
      const saved = await connectionApi.setBotTrigger(orgId, botId, pluginId, trigger, enabled);
      if (state.org.id === orgId) setBotTools(botId, { status: "ready", plugins: saved.plugins });
      return { ok: true };
    } catch (error) {
      return failure(error);
    }
  },

  /** Back to the original mock data. Also cancels bot replies still in progress, so none land afterwards. */
  reset() {
    cancelMockTimers();
    closeChatStreams();
    restoring = null;
    signUpMode = { mode: null, callbackUrl: null, loading: null };
    thisComputer.reset();
    appUpdate.reset();
    reportedTools = "";
    set(() => seed());
  },
};

function setBotTools(botId: string, tools: BotTools) {
  set((st) => ({ ...st, botTools: { ...st.botTools, [botId]: tools } }));
}

/** The list with this one in it, in its old place when it had one. */
function withOwnApi(items: OwnApi[], saved: OwnApi): OwnApi[] {
  return items.some((a) => a.id === saved.id) ? items.map((a) => (a.id === saved.id ? saved : a)) : [...items, saved];
}

const withoutPlugin = (botTools: State["botTools"], pluginId?: string): State["botTools"] =>
  Object.fromEntries(Object.entries(botTools).map(([botId, tools]) => [botId, { ...tools, plugins: tools.plugins.filter((p) => p.pluginId !== pluginId) }]));

/** MOCK: the bots' Tools with this app in them, still on where it was on. */
const withPlugin = (botTools: State["botTools"], api: OwnApi): State["botTools"] =>
  Object.fromEntries(
    Object.entries(botTools).map(([botId, tools]) => {
      const enabled = tools.plugins.some((p) => p.pluginId === api.pluginId && p.enabled);
      return [botId, { ...tools, plugins: [...tools.plugins.filter((p) => p.pluginId !== api.pluginId), { ...mock.ownApiPlugin(api), enabled }] }];
    }),
  );

/** MOCK: a saved app, with documentation as far as a link was given. */
function mockOwnApi({ name, address, about, keyKind, keyName, docsUrl }: OwnApiInput, apiId?: string): OwnApi {
  const known = state.ownApis.items.find((a) => a.id === apiId);
  return {
    id: known?.id ?? `api_${id()}`, pluginId: known?.pluginId ?? `api-${id()}`, name, address, about, keyKind, keyName: keyKind === "basic" ? null : (keyName ?? null),
    docsUrl: docsUrl ?? null, docsKind: docsUrl ? "page" : "none", docsProblem: null, operationCount: 0, operationsLeftOut: 0,
    ...(known && known.docsUrl === (docsUrl ?? null) ? { docsKind: known.docsKind, operationCount: known.operationCount } : {}),
  };
}

/** The API's owner fields for a connection: `botId` only for a bot's own account. */
function ownerFields(owner: ConnectionOwner): { ownerKind: ConnectionOwner["kind"]; botId?: string } {
  return owner.kind === "bot" ? { ownerKind: "bot", botId: owner.botId } : { ownerKind: owner.kind };
}

/** MOCK: a new bot and its DM, where it says hello first. Returns the DM's id. */
function createMockBot(input: NewBotInput) {
  const botId = `b_${id()}`;
  const threadId = `t_${id()}`;
  const handle = makeHandle(input.name, [...state.bots.map((b) => b.handle), ...state.users.map((u) => u.handle)]);
  const hello = `Hi! I'm ${input.name}. ${input.description || input.role} What should I work on first?`;

  set((st) => ({
    ...st,
    bots: [
      ...st.bots,
      { memoryEnabled: true, checksEnabled: true, carriesOn: true, computer: "browser", browserOnComputer: false, createdBy: st.currentUserId, ...input, id: botId, handle, status: "idle", statusText: "Just hired", connectionIds: [], createdAt: now(), spentThisMonthUsd: 0 },
    ],
    threads: [
      {
        id: threadId, kind: "dm", title: input.name, botId,
        participants: [{ type: "user", id: st.currentUserId }, { type: "bot", id: botId }],
        lastMessageAt: now(), lastMessagePreview: hello, unread: 0,
      },
      ...st.threads,
    ],
    messages: [...st.messages, { id: id(), threadId, author: { type: "bot", id: botId }, createdAt: now(), parts: [{ type: "text", text: hello }] }],
  }));
  return threadId;
}

/** What a bot hired from the marketplace may spend a month (the API's `HIRED_BUDGET_USD`). */
const HIRED_BUDGET_USD = 20;

/** A bot the API just made joins the team, and its DM opens (every bot has one). */
async function openNewBot(orgId: string, bot: Bot): Promise<ActionResult & { threadId?: string }> {
  set((st) => (st.org.id !== orgId ? st : { ...st, bots: [...st.bots, bot] }));
  try {
    const dm = toThread(await threadApi.openDm(orgId, bot.id));
    set((st) => (st.org.id !== orgId ? st : { ...st, threads: [...st.threads.filter((t) => t.id !== dm.id), dm] }));
    return { ok: true, threadId: dm.id };
  } catch {
    return { ok: false, error: `${bot.name} is on your team, but their chat didn't open. Reload the page to try again.` };
  }
}

/** Gives a new bot the account you already connected for one of its apps, so it can start at once. Says which, or why not. */
async function workThroughMyAccount(botId: string, pluginId: string): Promise<{ account?: string; error?: string }> {
  if (state.accounts.status !== "ready") await actions.loadConnections();
  const me = state.users.find((u) => u.id === state.currentUserId);
  const account = me && accountFor(state.accounts.items, pluginId, botId, me);
  if (!account) return {};
  const given = await actions.setBotTools(botId, [{ pluginId, enabled: true, connectionId: account.id }]);
  return given.ok ? { account: account.accountLabel } : { error: given.error };
}

/* ---------- Mock timers ---------- */
// Fake bot replies arrive on timers. They're tracked so reset() can cancel them;
// otherwise a reply started before a reset would appear in the fresh data.

const mockTimers = new Set<ReturnType<typeof setTimeout>>();

function later(run: () => void, ms: number) {
  const timer = setTimeout(() => {
    mockTimers.delete(timer);
    run();
  }, ms);
  mockTimers.add(timer);
}

function every(run: (stop: () => void) => void, ms: number) {
  const timer = setInterval(() => run(stop), ms);
  const stop = () => {
    clearInterval(timer);
    mockTimers.delete(timer);
  };
  mockTimers.add(timer);
}

function cancelMockTimers() {
  mockQueues.clear();
  mockDemoRuns.clear();
  // clearTimeout and clearInterval cancel either kind of timer.
  mockTimers.forEach((timer) => clearTimeout(timer));
  mockTimers.clear();
}

function pushBotMessage(threadId: string, botId: string, parts: Message["parts"], status?: Message["status"]) {
  const msg: Message = { id: id(), threadId, author: { type: "bot", id: botId }, parts, createdAt: now(), status };
  set((st) => ({
    ...st,
    messages: [...st.messages, msg],
    threads: st.threads.map((t) =>
      t.id === threadId
        ? { ...t, lastMessageAt: msg.createdAt, lastMessagePreview: previewOf(parts) || t.lastMessagePreview }
        : t,
    ),
  }));
  return msg.id;
}

/**
 * MOCK ONLY: who may be @mentioned by a bot in this chat. A group: its bots and lead. A DM: its
 * bot, plus every bot that has replied there (guests), as the API counts bots that had a run.
 */
function mockChatBots(s: State, thread: Thread): ChatBots {
  if (thread.kind === "group") {
    return { kind: "group", bots: thread.participants.filter((p) => p.type === "bot").map((p) => p.id), defaultBot: thread.leadBotId };
  }
  const guests = s.messages.filter((m) => m.threadId === thread.id && m.author.type === "bot").map((m) => m.author.id);
  return { kind: "dm", bots: [...new Set([...(thread.botId ? [thread.botId] : []), ...guests])], defaultBot: thread.botId };
}

/** MOCK ONLY: replies waiting their turn, per chat (one bot replies at a time, as on the API). */
const mockQueues = new Map<string, { reply: BotReply; trigger: string; afterTurn?: boolean }[]>();

function queueMockReplies(threadId: string, messageId: string, replies: BotReply[], trigger: string) {
  const queue = mockQueues.get(threadId) ?? [];
  const idle = queue.length === 0;
  for (const reply of replies) {
    const { botId } = reply;
    const afterTurn = state.runs.some((r) => r.threadId === threadId && r.botId === botId && r.status === "waiting_desktop");
    if (afterTurn) {
      // Written while the bot is on a local turn: the newest one's reply answers them all (ADR 0040).
      const earlier = queue.findIndex((q) => q.afterTurn && q.reply.botId === botId);
      if (earlier !== -1) queue.splice(earlier, 1);
      const runId = `mock-queued-${id()}`;
      setMockRun({ id: runId, threadId, botId, triggerMessageId: messageId, queued: true }, runId);
    }
    queue.push({ reply, trigger, afterTurn });
  }
  mockQueues.set(threadId, queue);
  if (idle && queue.length > 0) fakeBotReply(threadId, queue[0].reply, queue[0].trigger);
}

/** The messages that wait for a local turn stop waiting: for `botId`, as its reply starts, or all of them, on Stop. */
function dropMockQueued(threadId: string, botId?: string) {
  const isDropped = (r: ActiveRun) => r.threadId === threadId && r.queued && (botId ?? r.botId) === r.botId;
  if (!state.runs.some(isDropped)) return;
  set((st) => withRunStatus({ ...st, runs: st.runs.filter((r) => !isDropped(r)) }));
  if (!botId) mockQueues.set(threadId, (mockQueues.get(threadId) ?? []).filter((q) => !q.afterTurn));
}

/**
 * MOCK ONLY: a reply finished. Bots it @mentions get their turn one hop on (past the hop limit the
 * chat says the chain stopped), then the next queued reply starts.
 */
function finishMockReply(threadId: string, reply: BotReply, text: string) {
  const thread = state.threads.find((t) => t.id === threadId);
  const queue = mockQueues.get(threadId) ?? [];
  queue.shift();
  if (thread) {
    const routing = routeMessage(mockChatBots(state, thread), text, { orgBots: state.bots, hopLimit: HOP_LIMIT, byBot: reply });
    queue.push(...routing.replies.map((next) => ({ reply: next, trigger: text })));
    if (routing.chainStopped) pushSystemNotice(threadId, chainStoppedText(HOP_LIMIT));
  }
  if (queue.length === 0) return void mockQueues.delete(threadId);
  fakeBotReply(threadId, queue[0].reply, queue[0].trigger);
}

function pushSystemNotice(threadId: string, text: string) {
  const msg: Message = { id: id(), threadId, author: { type: "system", id: "system" }, parts: [{ type: "text", text }], createdAt: now() };
  set((st) => ({ ...st, messages: [...st.messages, msg] }));
}

/**
 * MOCK ONLY: what a fake bot says. It repeats the request (with its @s dropped, so quoting never
 * mentions anyone). Asked to "relay", it passes the work to the next bot in the chat, so the demo
 * shows bots handing over to each other until the hop limit stops the chain.
 */
function mockReplyText(threadId: string, botId: string, trigger: string): string {
  const quote = trigger.replaceAll("@", "").slice(0, 60) + (trigger.length > 60 ? "…" : "");
  const text = `Got it. I'll take care of “${quote}” and report back here. (This is mock data; real bots arrive with the API.)`;
  const thread = state.threads.find((t) => t.id === threadId);
  if (!thread || !/\brelay\b/i.test(trigger)) return text;
  const bots = mockChatBots(state, thread).bots;
  const next = bots[(bots.indexOf(botId) + 1) % bots.length];
  const handle = next && next !== botId ? state.bots.find((b) => b.id === next)?.handle : undefined;
  return handle ? `${text} Relay: passing it on to @${handle}.` : text;
}

/** MOCK ONLY: simulates a bot streaming a reply. Real replies arrive over realtime. */
function fakeBotReply(threadId: string, reply: BotReply, userText: string) {
  dropMockQueued(threadId, reply.botId);
  const bot = state.bots.find((b) => b.id === reply.botId);
  if (!bot) return finishMockReply(threadId, reply, "");
  if (bot.id === chiefDemo.chiefId && chiefDemo.trigger.test(userText)) return playChiefDemo(threadId, reply);
  const full = mockReplyText(threadId, bot.id, userText);
  if (localDemoTurn(bot)) return playLocalTurnDemo(threadId, reply, bot, full, waitingDemo.demoWaitFor(userText));
  if (helpersDemo.trigger.test(userText)) return playHelpersDemo(threadId, reply, bot);
  streamMockReply(threadId, bot, full, () => finishMockReply(threadId, reply, full));
}

const setBotStatus = (botId: string, status: Bot["status"], statusText: string) =>
  set((st) => ({ ...st, bots: st.bots.map((b) => (b.id === botId ? { ...b, status, statusText } : b)) }));

/**
 * MOCK ONLY: a bot thinks for a moment, then writes `text` two words at a time. `done` gets the
 * reply's id. `isStopped` ends it early (a person pressed Stop): the words so far stay. `cards` go above the words.
 */
function streamMockReply(threadId: string, bot: Bot, text: string, done: (messageId: string) => void, isStopped = () => false, cards: MessagePart[] = []) {
  setBotStatus(bot.id, "working", "Thinking…");
  const reasoning = `Reading the request, checking ${bot.name}'s tools and memory, planning steps.`;

  later(() => {
    if (isStopped()) return setBotStatus(bot.id, "idle", "Stopped");
    const msgId = pushBotMessage(threadId, bot.id, [{ type: "reasoning", text: reasoning, durationSec: 2 }, ...cards, { type: "text", text: "" }], "streaming");
    writeMockWords(threadId, bot, msgId, text, done, isStopped);
  }, 600);
}

/** MOCK ONLY: `text` arrives in the reply `msgId`, two words at a time. */
function writeMockWords(threadId: string, bot: Bot, msgId: string, text: string, done: (messageId: string) => void, isStopped: () => boolean) {
  const words = text.split(" ");
  let i = 0;
  every((stop) => {
    const stopped = isStopped();
    i += 2;
    const finished = stopped || i >= words.length;
    const shown = words.slice(0, stopped ? i - 2 : i).join(" ");
    set((st) => ({
      ...st,
      messages: st.messages.map((m) =>
        m.id === msgId
          ? { ...m, status: finished ? "complete" : "streaming", parts: m.parts.map((p) => (p.type === "text" ? { ...p, text: shown } : p)) }
          : m,
      ),
    }));
    if (!finished) return;
    stop();
    // The reply started empty, so the chat list shows its words only now.
    if (shown) set((st) => ({ ...st, threads: st.threads.map((t) => (t.id === threadId ? { ...t, lastMessagePreview: shown } : t)) }));
    setBotStatus(bot.id, "idle", stopped ? "Stopped" : "Just replied");
    if (!stopped) done(msgId);
  }, 60);
}

/* ---------- MOCK ONLY: the Chief demo (handoffs, ADR 0014) ----------
 * Chief hands two Tasks to teammates and pauses (`waiting_handoff`). Each teammate works and
 * replies in turn, and its card moves from queued to working to done. Then Chief resumes and
 * writes one combined answer as a new message. It's the API's flow, played on timers.
 */

interface MockDemoRun {
  threadId: string;
  reply: BotReply;
  taskIds: string[];
  /** On a computer: the reply it's working on, and the cards to finish it with. */
  text?: string;
  cards?: MessagePart[];
  /** Goes on with a turn that was parked until a person or a teammate answered. */
  carryOn?: () => void;
}

/** Demo runs still going, by run id: what Stop needs to wind one down, and another model to take one over. */
const mockDemoRuns = new Map<string, MockDemoRun>();

function setMockRun(run: ActiveRun | null, runId: string) {
  set((st) => withRunStatus({ ...st, runs: [...st.runs.filter((r) => r.id !== runId), ...(run ? [run] : [])] }));
}

function changeMockTask(change: TaskChange) {
  set((st) => ({ ...st, messages: withTaskChangeIn(st.messages, change), taskChanges: { ...st.taskChanges, [change.taskId]: change } }));
}

function playChiefDemo(threadId: string, reply: BotReply) {
  const chief = state.bots.find((b) => b.id === reply.botId)!;
  const runId = `mock-run-${id()}`;
  const taskIds = chiefDemo.tasks.map(() => `mock-task-${id()}`);
  const isStopped = () => !mockDemoRuns.has(runId);
  mockDemoRuns.set(runId, { threadId, reply, taskIds });
  setMockRun({ id: runId, threadId, botId: chief.id }, runId);

  later(() => {
    if (isStopped()) return;
    pushBotMessage(threadId, chief.id, [
      { type: "text", text: chiefDemo.opener },
      ...chiefDemo.tasks.map((t, i) => ({ type: "handoff" as const, taskId: taskIds[i], fromBotId: chief.id, toBotId: t.toBotId, task: t.task, status: "queued" as const })),
    ]);
    setMockRun({ id: runId, threadId, botId: chief.id, status: "waiting_handoff", taskIds }, runId);
    later(() => workOnTask(0), 700);
  }, 600);

  // Teammates take their turns one after another in this chat, as on the API.
  function workOnTask(index: number) {
    if (isStopped()) return;
    const task = chiefDemo.tasks[index];
    const bot = state.bots.find((b) => b.id === task?.toBotId);
    if (!task || !bot) return resume();
    changeMockTask({ taskId: taskIds[index], status: "working" });
    streamMockReply(threadId, bot, task.reply, (messageId) => {
      changeMockTask({ taskId: taskIds[index], status: "done", resultMessageId: messageId, resultPreview: taskPreview(task.reply) });
      later(() => workOnTask(index + 1), 500);
    }, isStopped);
  }

  function resume() {
    setMockRun({ id: runId, threadId, botId: chief.id, status: "running" }, runId);
    streamMockReply(threadId, chief, chiefDemo.finalAnswer, () => {
      mockDemoRuns.delete(runId);
      setMockRun(null, runId);
      finishMockReply(threadId, reply, chiefDemo.finalAnswer);
    }, isStopped);
  }
}

/* ---------- MOCK ONLY: the helpers demo (ADR 0047) ----------
 * Asked to compare things, a bot sends out four helpers. They read at the same time in one line of its
 * reply, come back one by one, and the bot writes its answer under them.
 */

function playHelpersDemo(threadId: string, reply: BotReply, bot: Bot) {
  const runId = `mock-run-${id()}`;
  const isStopped = () => !mockDemoRuns.has(runId);
  mockDemoRuns.set(runId, { threadId, reply, taskIds: [] });
  setBotStatus(bot.id, "working", "Reading with 4 helpers");
  const [first, ...changes] = helpersDemo.steps;
  const partId = `mock-helpers-${id()}`;
  const msgId = pushBotMessage(threadId, bot.id, [{ type: "helpers", id: partId, helpers: first }, { type: "text", text: "" }], "streaming");
  setMockRun({ id: runId, threadId, botId: bot.id, messageId: msgId, status: "running" }, runId);
  const change = (next: (helper: Helper) => Helper | undefined) =>
    set((st) => ({
      ...st,
      messages: st.messages.map((m) => (m.id === msgId ? { ...m, parts: m.parts.map((p) => (p.type === "helpers" ? { ...p, helpers: p.helpers.map((h) => next(h) ?? h) } : p)) } : m)),
    }));

  every((stop) => {
    const changed = isStopped() ? undefined : changes.shift();
    if (changed) return change((helper) => changed.find((h) => h.n === helper.n));
    stop();
    if (isStopped()) change((helper) => (helper.status === "working" ? { ...helper, status: "failed", now: undefined, error: "Stopped before it finished." } : undefined));
    writeMockWords(threadId, bot, msgId, helpersDemo.answer, () => {
      mockDemoRuns.delete(runId);
      setMockRun(null, runId);
      finishMockReply(threadId, reply, helpersDemo.answer);
    }, isStopped);
  }, 900);
}

/* ---------- MOCK ONLY: a turn on Ali's PC (local agents, ADR 0033) ----------
 * A bot set to a tool on a linked computer waits for it, works there for a few seconds with the
 * tool's status changing, then writes its reply: what the chat shows while a run is `waiting_desktop`.
 */

/** The turn a bot's model would start on a demo computer, if its tool is ready there. */
function localDemoTurn(bot: Bot): LocalTurn | null {
  const local = bot.modelId ? parseLocalModel(bot.modelId) : null;
  if (!local) return null;
  const desktop = state.desktops.items.find((d) => d.agents.some((a) => a.id === local.agent && a.status === "ready"));
  const agent = desktop?.agents.find((a) => a.id === local.agent);
  if (!desktop || !agent) return null;
  return {
    id: `mock-turn-${id()}`, state: "queued", desktopId: desktop.id, desktopName: desktop.name, agent: agent.id, agentName: agent.name, model: local.model,
    waitingSince: now(),
  };
}

const LOCAL_DEMO_STEPS = ["Reading the request", "Looking through the folder", "Writing notes.md"];

function playLocalTurnDemo(threadId: string, reply: BotReply, bot: Bot, text: string, wait?: waitingDemo.DemoWait) {
  const queued = localDemoTurn(bot)!;
  const runId = `mock-run-${id()}`;
  const demo: MockDemoRun = { threadId, reply, taskIds: [], text };
  mockDemoRuns.set(runId, demo);
  const messageId = pushBotMessage(threadId, bot.id, [], "streaming");
  setMockRun({ id: runId, threadId, botId: bot.id, messageId, status: "waiting_desktop", localTurn: queued }, runId);
  playMockTurn(runId, demo, wait);
}

/** The run's turn moves on, or ends (no turn), as `local_turn_updated` would say. */
const moveMockTurn = (runId: string, turn: LocalTurn | undefined) =>
  set((st) => withRunStatus({ ...st, runs: st.runs.map((r) => (r.id === runId ? { ...r, ...withTurn(r, turn, now()) } : r)) }));

/** The run's queued turn is taken, works through its steps (with a wait on the way) and writes its reply. */
function playMockTurn(runId: string, demo: MockDemoRun, wait?: waitingDemo.DemoWait) {
  // Stopped, or taken over by another model (which plays under an entry of its own): this one is over.
  const isLive = () => mockDemoRuns.get(runId) === demo;
  const move = (change: Partial<LocalTurn>) => {
    const turn = state.runs.find((r) => r.id === runId)?.localTurn;
    if (isLive() && turn) moveMockTurn(runId, { ...turn, waitingSince: undefined, waitingReason: undefined, resumeAt: undefined, ...change });
  };
  const workFrom = (step: number) => {
    if (!isLive()) return;
    if (step === LOCAL_DEMO_STEPS.length) return writeMockReply(runId, demo);
    move({ state: "working", detail: LOCAL_DEMO_STEPS[step], startedAt: state.runs.find((r) => r.id === runId)?.localTurn?.startedAt ?? now() });
    later(() => (wait && step === 1 && wait.reason !== "offline" ? waitThen(step + 1) : workFrom(step + 1)), 1_600);
  };
  const waitThen = (step: number) => {
    if (!wait || !isLive()) return;
    const resumeAt = wait.turn.state === "waiting_limit" && !wait.unknownReset ? new Date(Date.now() + wait.ms).toISOString() : undefined;
    move({ ...wait.turn, waitingSince: now(), ...(resumeAt ? { resumeAt } : {}) });
    demo.carryOn = () => {
      demo.carryOn = undefined;
      workFrom(step);
    };
    if (wait.reason === "approval") return askMockApproval(runId, demo);
    if (wait.reason === "teammate") return handMockTask(runId, demo);
    later(resumeWhenAllowed, wait.ms);
  };
  // One that asks first stays where it is until someone pressed Carry on.
  const resumeWhenAllowed = () => {
    if (!isLive()) return;
    if (state.runs.find((r) => r.id === runId)?.localTurn?.waitingReason === "ask") return later(resumeWhenAllowed, 1_000);
    demo.carryOn?.();
  };
  // A computer that's off is waited for before anything starts; the other waits come in the middle.
  later(() => (wait?.reason === "offline" ? waitThen(0) : workFrom(0)), 1_200);
}

/** A card in the reply being worked on, kept for the finished one. */
function addMockCard(runId: string, demo: MockDemoRun, card: MessagePart) {
  demo.cards = [...(demo.cards ?? []), card];
  const messageId = state.runs.find((r) => r.id === runId)?.messageId;
  set((st) => ({ ...st, messages: st.messages.map((m) => (m.id === messageId ? { ...m, parts: [...m.parts, card] } : m)) }));
}

/** The agent asks before it goes on: its turn is parked until you decide on the card. */
function askMockApproval(runId: string, demo: MockDemoRun) {
  const { threadId, reply: { botId } } = demo;
  const { desktopId = "", desktopName, agent, agentName } = state.runs.find((r) => r.id === runId)!.localTurn!;
  const approval: Approval = {
    ...waitingDemo.approval, id: `mock-approval-${id()}`, runId, threadId, botId, status: "pending", requestedAt: now(),
    desktop: { id: desktopId, name: desktopName, agent, agentName },
  };
  set((st) => ({ ...st, approvals: [approval, ...st.approvals] }));
  addMockCard(runId, demo, { type: "approval", approvalId: approval.id });
}

/** The agent hands a Task to a teammate: its turn is parked until that's done. */
function handMockTask(runId: string, demo: MockDemoRun) {
  const { threadId, reply: { botId } } = demo;
  const { toBotId, task, reply } = waitingDemo.handoff;
  const teammate = state.bots.find((b) => b.id === toBotId);
  if (!teammate) return demo.carryOn?.();
  const taskId = `mock-task-${id()}`;
  demo.taskIds.push(taskId);
  addMockCard(runId, demo, { type: "handoff", taskId, fromBotId: botId, toBotId, task, status: "working" });
  later(() => {
    if (mockDemoRuns.get(runId) !== demo) return;
    streamMockReply(threadId, teammate, reply, (messageId) => {
      const done: TaskChange = { taskId, status: "done", resultMessageId: messageId, resultPreview: taskPreview(reply) };
      changeMockTask(done);
      demo.cards = demo.cards?.map((card) => (card.type === "handoff" && card.taskId === taskId ? { ...card, ...done } : card));
      demo.carryOn?.();
    }, () => mockDemoRuns.get(runId) !== demo);
  }, 8_000);
}

/** The turn is over: the reply is written, and says what it waited for. */
function writeMockReply(runId: string, demo: MockDemoRun) {
  const { threadId, reply, text = "", cards } = demo;
  const bot = state.bots.find((b) => b.id === reply.botId);
  if (!bot) return;
  moveMockTurn(runId, undefined);
  const { messageId: unfinished, waited } = state.runs.find((r) => r.id === runId) ?? {};
  set((st) => ({ ...st, messages: st.messages.filter((m) => m.id !== unfinished) }));
  setMockRun({ id: runId, threadId, botId: bot.id, status: "running" }, runId);
  streamMockReply(threadId, bot, text, (messageId) => {
    mockDemoRuns.delete(runId);
    set((st) => ({ ...st, messages: st.messages.map((m) => (m.id === messageId ? withKnownWait(m, waited) : m)) }));
    setMockRun(null, runId);
    finishMockReply(threadId, reply, text);
  }, () => mockDemoRuns.get(runId) !== demo, cards);
}

/** MOCK ONLY: Use another model. Another agent on Ali's PC starts on it, or a provider's model writes the reply. */
function switchMockTurn(runId: string, modelId: string) {
  const turn = state.runs.find((r) => r.id === runId)?.localTurn;
  const before = mockDemoRuns.get(runId);
  if (!turn || !before) return;
  const demo = { ...before, carryOn: undefined };
  mockDemoRuns.set(runId, demo);
  const local = parseLocalModel(modelId);
  if (!local) return writeMockReply(runId, demo);
  const { id: turnId, desktopId, desktopName, plan, requesterId } = turn;
  moveMockTurn(runId, {
    id: turnId, state: "queued", desktopId, desktopName, plan, requesterId, waitingSince: now(),
    agent: local.agent, agentName: localAgentName(local.agent), model: local.model,
  });
  playMockTurn(runId, demo);
}

/**
 * MOCK ONLY: Talent Scout's wait for a Claude limit is in the demo from the start; opening its chat (or
 * writing there) gives it a real reset time, and it really carries on then. Once: a stopped one stays stopped.
 */
function startWaitingDemo(threadId: string) {
  const { run, runId, answer, finishedPlan } = waitingDemo;
  if (threadId !== waitingDemo.threadId || mockDemoRuns.has(runId) || !state.runs.some((r) => r.id === runId)) return;
  const reply: BotReply = { botId: run.botId!, hop: 0, reason: "dm_bot" };
  const demo: MockDemoRun = { threadId, reply, taskIds: [], text: answer, cards: [finishedPlan] };
  mockDemoRuns.set(runId, demo);
  mockQueues.set(threadId, [{ reply, trigger: "" }]);
  // On the hour, at least one away, as these limits do; and the minute after it the API waits.
  const resumeAt = new Date(Date.now() + 2 * 3_600_000);
  resumeAt.setMinutes(1, 0, 0);
  moveMockTurn(runId, { ...run.localTurn!, waitingSince: new Date(Date.now() - 25 * 60_000).toISOString(), resumeAt: resumeAt.toISOString() });
  later(() => mockDemoRuns.get(runId) === demo && playMockTurn(runId, demo), resumeAt.getTime() - Date.now());
}

/** MOCK ONLY: Stop on a demo run. Its open Tasks are cancelled, as the API does when a parent ends first. */
function stopMockRun(runId: string) {
  const run = mockDemoRuns.get(runId);
  if (!run) return;
  mockDemoRuns.delete(runId);
  const unfinished = state.runs.find((r) => r.id === runId && r.status === "waiting_desktop")?.messageId;
  const chief = state.bots.find((b) => b.id === run.reply.botId);
  for (const taskId of run.taskIds) {
    if (!isTaskOpen(state.taskChanges[taskId]?.status ?? "queued")) continue;
    changeMockTask({ taskId, status: "cancelled", error: `Cancelled: ${chief?.name ?? "the bot"} stopped before it finished.` });
  }
  setMockRun(null, runId);
  // A reply still waiting for a computer goes with it, unless it holds something already: that stays, as it is.
  set((st) => ({
    ...st,
    approvals: st.approvals.map((a) => (a.runId === runId && a.status === "pending" ? { ...a, status: "expired" as const } : a)),
    messages: st.messages
      .filter((m) => !(m.status === "streaming" && m.parts.length === 0 && m.threadId === run.threadId))
      .map((m) => (m.id === unfinished ? { ...m, status: "complete" as const } : m)),
  }));
  finishMockReply(run.threadId, run.reply, "");
}

/* ---------- Memory helpers ---------- */

/** The latest request per bot, so an older search answering late can't replace a newer one. */
const memoryRequests = new Map<string, number>();

function setMemoryList(botId: string, list: MemoryList) {
  set((st) => ({ ...st, memoryLists: { ...st.memoryLists, [botId]: list } }));
}

/**
 * After a memory change is saved: a load or search sent before it may answer with the memory as
 * it was (a forgotten one brought back), so its answer is ignored. A list still loading is loaded
 * again, so it settles on the state after the change.
 */
function supersedeMemoryLoads(botId: string) {
  if (isDemoMode()) return;
  memoryRequests.set(botId, (memoryRequests.get(botId) ?? 0) + 1);
  const list = state.memoryLists[botId];
  if (list?.status === "loading") void actions.loadMemories(botId, list.query);
}

/** Changes the items of a bot's open list, if it has one. */
function updateMemoryList(botId: string, change: (items: MemoryItem[]) => MemoryItem[]) {
  set((st) => {
    const list = st.memoryLists[botId];
    return list ? { ...st, memoryLists: { ...st.memoryLists, [botId]: { ...list, items: change(list.items) } } } : st;
  });
}

/** MOCK: a bot's memories, newest first, keeping those that contain `query`. */
function mockMemoriesOf(memories: MemoryItem[], botId: string, query: string) {
  const needle = query.trim().toLowerCase();
  return memories
    .filter((m) => m.botId === botId && m.text.toLowerCase().includes(needle))
    .sort((a, b) => (b.updatedAt ?? b.createdAt ?? "").localeCompare(a.updatedAt ?? a.createdAt ?? ""));
}

/* ---------- Selectors ---------- */

export const selectBot = (botId?: string) => (s: State) => s.bots.find((b) => b.id === botId);
export const selectThread = (threadId?: string) => (s: State) => s.threads.find((t) => t.id === threadId);
export const selectPendingApprovals = (s: State) => s.approvals.filter((a) => a.status === "pending");

/* ---------- Named hooks: what screens actually use ---------- */
// Each hook reads one clear slice of data. Screens never write selectors themselves.

const newestFirst = (a: Thread, b: Thread) => b.lastMessageAt.localeCompare(a.lastMessageAt);

export const useOrg = () => useStore(useCallback((s: State) => s.org, []));
export const useOrgs = () => useStore(useCallback((s: State) => s.orgs, []));
export const useAuthStatus = () => useStore(useCallback((s: State) => s.authStatus, []));
export const useIsGuest = () => useStore(useCallback((s: State) => s.guest, []));
/** True while the server's database doesn't answer, so nothing can be read or saved. Never in the demo. */
export const useDatabaseAway = () => useStore(useCallback((s: State) => s.databaseAway && !s.guest, []));

/*
 * The sign-up mode, asked once per page load (it only changes when the server restarts). Kept
 * apart from `state` since it belongs to the server, not to who is signed in. If the API can't
 * be reached it reads as open, so the form shows and sign-up itself says what's wrong.
 */
let signUpMode: { mode: SignUpMode | null; callbackUrl: string | null; loading: Promise<void> | null } = {
  mode: null,
  callbackUrl: null,
  loading: null,
};
const signUpModeListeners = new Set<() => void>();

function subscribeSignUpMode(listener: () => void) {
  signUpModeListeners.add(listener);
  if (!isDemoMode() && !signUpMode.loading) {
    const current = signUpMode;
    current.loading = authApi.options().then(
      ({ signUpMode: mode, oauthCallbackUrl }) => {
        current.mode = mode;
        current.callbackUrl = oauthCallbackUrl ?? null;
      },
      () => void (current.mode = "open"),
    ).then(() => signUpModeListeners.forEach((notify) => notify()));
  }
  return () => void signUpModeListeners.delete(listener);
}

/** Open, invite-only or closed; null until the API answers (and on the server). Always open in the demo. */
export function useSignUpMode(): SignUpMode | null {
  return useSyncExternalStore(
    subscribeSignUpMode,
    () => (isDemoMode() ? "open" : signUpMode.mode),
    () => null,
  );
}
/**
 * True when screens show the demo (no API, or a guest). Screens the API doesn't cover yet use it
 * to say so instead of pretending to work.
 */
export const useIsDemo = () => useStore(useCallback((s: State) => isDemo(s), []));
export const useCurrentUser = () => useStore(useCallback((s: State) => s.users.find((u) => u.id === s.currentUserId)!, []));
export const useUser = (id?: string) => useStore(useCallback((s: State) => s.users.find((u) => u.id === id), [id]));
export const useBot = (id?: string) => useStore(useCallback((s: State) => s.bots.find((b) => b.id === id), [id]));

/** A person's message waiting its turn behind the reply being written, and the bot writing it. */
export interface QueuedRun {
  runId: string;
  /** The bot working in the chat now: the one that reads it if you Send now. */
  botId: string;
  sendingNow: boolean;
  /** That bot is on a local turn: it can't read this in the middle, so all such messages are answered when it's done (ADR 0040). */
  afterTurn?: true;
}

/**
 * Whether this message waits its turn behind a reply its own bot is writing (ADR 0022), so Send now
 * can have that bot read it at its next step. A bot only reads its own new messages: one waiting for
 * another bot isn't offered it (just sent, its bot isn't known yet; the API then says so).
 */
export function queuedRunOf(st: Pick<State, "runs">, messageId: string): QueuedRun | undefined {
  const run = st.runs.find((r) => r.triggerMessageId === messageId && r.queued);
  if (!run) return undefined;
  const working = st.runs.find(
    (r) => r.threadId === run.threadId && r.id !== run.id && !r.queued && r.botId !== undefined && (run.botId ?? r.botId) === r.botId,
  );
  if (!working?.botId) return undefined;
  return { runId: run.id, botId: working.botId, sendingNow: Boolean(run.sendingNow), ...(working.status === "waiting_desktop" ? { afterTurn: true } : {}) };
}

/** How many of its writer's messages wait together for the same local turn, on the newest of them; 0 on the others. */
export const useWaitingTogether = (messageId: string): number =>
  useStore(
    useCallback(
      (s: State) => {
        const queued = queuedRunOf(s, messageId);
        const message = s.messages.find((m) => m.id === messageId);
        if (!queued?.afterTurn || !message) return 0;
        const together = s.messages.filter(
          (m) => m.threadId === message.threadId && m.author.id === message.author.id && queuedRunOf(s, m.id)?.botId === queued.botId,
        );
        return together.at(-1)?.id === messageId ? together.length : 0;
      },
      [messageId],
    ),
  );

export const useQueuedRun = (messageId: string) => useStore(useCallback((s: State) => queuedRunOf(s, messageId), [messageId]));
export const useModel = (id?: string) => useStore(useCallback((s: State) => s.models.find((m) => m.id === id), [id]));
export const useThread = (id?: string) => useStore(useCallback((s: State) => s.threads.find((t) => t.id === id), [id]));

/** Whether you may change this group's lead: its creator, and the organization's owners and admins. */
export const useCanChangeLead = (thread: Thread) =>
  useStore(
    useCallback(
      (s: State) => {
        const me = s.users.find((u) => u.id === s.currentUserId);
        return thread.kind === "group" && (thread.createdBy === s.currentUserId || me?.role === "owner" || me?.role === "admin");
      },
      [thread.kind, thread.createdBy],
    ),
  );

/** All threads, newest activity first. */
export const useThreads = () => useStore(useCallback((s: State) => [...s.threads].sort(newestFirst), []));

/** The thread with the most recent activity (home used to open it on bigger screens; unused since the home dashboard). */
export const useLatestThreadId = () => useStore(useCallback((s: State) => [...s.threads].sort(newestFirst)[0]?.id, []));

/** API only: whether this chat's messages have arrived. Undefined in the mock, which has them all. */
export const useThreadLoad = (threadId: string) => useStore(useCallback((s: State) => s.threadLoads[threadId], [threadId]));

/** True while a message in this chat waits for its reply to start: for a moment, or behind a reply being written. */
export const useIsWaitingToStart = (threadId: string) =>
  useStore(useCallback((s: State) => s.runs.some((r) => r.threadId === threadId && r.queued), [threadId]));

/** True while a message in this chat waits for the server's worker, and not behind a reply (ADR 0061). */
export const useIsWaitingForWorker = (threadId: string) =>
  useStore(
    useCallback(
      (s: State) => {
        const runs = s.workerSleeps ? s.runs.filter((r) => r.threadId === threadId) : [];
        return runs.some((r) => r.queued) && runs.every((r) => r.queued);
      },
      [threadId],
    ),
  );

/** API only: whether this run is still going (or waits its turn, or for someone). */
export const useIsRunGoing = (runId: string | undefined) =>
  useStore(useCallback((s: State) => runId !== undefined && s.runs.some((r) => r.id === runId), [runId]));

/** True while a bot is replying in this chat, so the composer can offer Stop. */
export const useIsReplying = (threadId: string) =>
  useStore(useCallback((s: State) => s.runs.some((r) => r.threadId === threadId), [threadId]));

/**
 * What a chat's bot is doing: "working" while any run of it is running (or about to), "waiting"
 * when every run is paused for a person (an approval, a check, handed-off tasks), else null.
 */
export const useChatActivity = (threadId: string) =>
  useStore(
    useCallback(
      (s: State): "working" | "waiting" | null => {
        const runs = s.runs.filter((r) => r.threadId === threadId);
        if (runs.length === 0) return null;
        // A run waiting for a desktop is working there (ADR 0033).
        return runs.some((r) => !r.status || r.status === "running" || r.status === "waiting_desktop") ? "working" : "waiting";
      },
      [threadId],
    ),
  );

/**
 * Whether everything going on in the chat is a local agent's work: it can't read a message in the middle, so what
 * you write now is read when it's done (ADR 0040), and Send now has nothing to offer.
 */
export const useReadsWhenDone = (threadId: string) =>
  useStore(
    useCallback(
      (s: State) => {
        const working = s.runs.filter((r) => r.threadId === threadId && !r.queued);
        return working.length > 0 && working.every((r) => r.status === "waiting_desktop");
      },
      [threadId],
    ),
  );

export const useThreadMessages = (threadId: string) =>
  useStore(useCallback((s: State) => s.messages.filter((m) => m.threadId === threadId), [threadId]));

/** Whether the chat has gone on after this message. */
export const useChatMovedOn = ({ id, threadId }: Pick<Message, "id" | "threadId">) =>
  useStore(useCallback((s: State) => {
    const index = s.messages.findIndex((m) => m.id === id);
    return index !== -1 && s.messages.some((m, i) => i > index && m.threadId === threadId);
  }, [id, threadId]));

/** The name of the person a reply's run works for, when that isn't you: only they may continue it or try it again. */
export const useWhoseRun = ({ requesterId }: Pick<Message, "requesterId">): string | undefined =>
  useStore(useCallback((s: State) => {
    if (!requesterId || requesterId === s.currentUserId) return undefined;
    return s.users.find((u) => u.id === requesterId)?.name ?? "Someone else";
  }, [requesterId]));

export const useApproval = (id: string) => useStore(useCallback((s: State) => s.approvals.find((a) => a.id === id), [id]));
/** A bot's record (ADR 0041); undefined until `loadBotTrust` asks for it. */
export const useBotTrust = (botId: string) => useStore(useCallback((s: State) => s.botTrust[botId], [botId]));

export type { ActiveRun };

/** API only: runs in this chat that stopped until a person checks on them. */
export const useRunsNeedingAttention = (threadId: string) =>
  useStore(useCallback((s: State) => s.runs.filter((r) => r.threadId === threadId && r.status === "needs_attention"), [threadId]));
/** Runs in this chat paused until the Tasks they handed off have ended (ADR 0014). */
export const useRunsWaitingOnTasks = (threadId: string) =>
  useStore(useCallback((s: State) => s.runs.filter((r) => r.threadId === threadId && r.status === "waiting_handoff"), [threadId]));

/**
 * The teammates a waiting run waits for: the owners of its open Tasks, or of all its Tasks once
 * none is open (it's about to resume). Its Tasks are the ones the stream named; a chat opened
 * mid-wait doesn't know them, so it reads the open cards in the run's bot's messages.
 */
export const useWaitedOnBots = (run: ActiveRun) => {
  const { threadId, botId, taskIds } = run;
  const key = taskIds?.join(" ");
  return useStore(
    useCallback(
      (s: State) => {
        const ids = key?.split(" ");
        const cards = s.messages
          .filter((m) => m.threadId === threadId && (ids || m.author.id === botId))
          .flatMap((m) => m.parts.filter((p) => p.type === "handoff"))
          .filter((p) => (ids ? ids.includes(p.taskId) : isTaskOpen(p.status)));
        const open = cards.filter((p) => isTaskOpen(p.status));
        return [...new Set((open.length > 0 ? open : cards).map((p) => p.toBotId))];
      },
      [threadId, botId, key],
    ),
  );
};

/** "While you were away" on Home (`actions.loadAway`). */
export const useAway = () => useStore(useCallback((s: State) => s.away, []));
/** Your daily email; null until the report or `actions.loadDailyEmail` brought it. */
/** Your notifications; null until `loadPush` has read them. */
export const usePush = () => useStore(useCallback((s: State) => s.push, []));
/** The organization's Slack app; null until `loadSlackTeam` has read it. */
export const useSlackTeam = () => useStore(useCallback((s: State) => s.slackTeam, []));
/** Your own Slack connection; null until `loadMySlack` has read it. */
export const useMySlack = () => useStore(useCallback((s: State) => s.mySlack, []));
export const useDailyEmail = () => useStore(useCallback((s: State) => s.dailyEmail, []));

export const usePendingApprovalCount = () => useStore(useCallback((s: State) => selectPendingApprovals(s).length, []));

/**
 * The turn on a member's desktop that this reply is waiting for (ADR 0033): null while its run waits
 * for a desktop whose turn isn't known yet, undefined when it isn't waiting for one.
 */
export const useReplyLocalTurn = (messageId: string): LocalTurn | null | undefined =>
  useStore(
    useCallback(
      (s: State) => {
        const run = s.runs.find((r) => r.status === "waiting_desktop" && (r.messageId === messageId || typingId(r.id) === messageId));
        return run ? (run.localTurn ?? null) : undefined;
      },
      [messageId],
    ),
  );

/** Which round of its limits the run writing this reply is in, once it goes on by itself (ADR 0054). */
export const useWorkRound = (messageId: string): WorkRound | undefined =>
  useStore(
    useCallback((s: State) => s.runs.find((r) => r.messageId === messageId || typingId(r.id) === messageId)?.round, [messageId]),
  );

/** The run writing this reply, while its local turn waits (ADR 0040). */
export const useWaitingRun = (messageId: string): ActiveRun | undefined =>
  useStore(
    useCallback((s: State) => s.runs.find((r) => isWaitingRun(r) && (r.messageId === messageId || typingId(r.id) === messageId)), [messageId]),
  );

/** The first approval a run waits for: where its card is. */
export const usePendingApprovalOf = (runId: string): string | undefined =>
  useStore(useCallback((s: State) => s.approvals.find((a) => a.runId === runId && a.status === "pending")?.id, [runId]));

/** A bot's runs that wait like that, for its page. */
export const useBotWaits = (botId: string): ActiveRun[] =>
  useStore(useCallback((s: State) => s.runs.filter((r) => r.botId === botId && isWaitingRun(r)), [botId]));

/** Whose computer and plan a local turn uses, as far as this page knows. */
export const useRequester = (of: { threadId: string; requesterId?: string; triggerMessageId?: string }): Requester => {
  const { threadId, requesterId, triggerMessageId } = of;
  return useStore(useCallback((s: State) => requesterOf(s, { threadId, requesterId, triggerMessageId }), [threadId, requesterId, triggerMessageId]));
};

/** Your linked desktops (Settings → Local agents); `actions.loadDesktops` fills them on the API. */
export const useDesktops = () => useStore(useCallback((s: State) => s.desktops, []));

/** This computer, as the desktop app sees it, live. In a browser: not in the app, no state. */
export function useLocalAgentsBridge(): LocalAgentsBridge {
  return useSyncExternalStore(thisComputer.subscribe, thisComputer.get, () => NOT_KNOWN);
}

/** The desktop app's own update, live. `available` is false in a browser and in apps without updates. */
export function useAppUpdate(): AppUpdateView {
  return useSyncExternalStore(appUpdate.subscribe, appUpdate.get, () => NO_UPDATES);
}

export const useBotRoutines = (botId?: string) =>
  useStore(useCallback((s: State) => s.routines.filter((r) => r.botId === botId), [botId]));

/** A bot's memories as last loaded with `actions.loadMemories`; undefined until then. */
export const useMemoryList = (botId?: string) =>
  useStore(useCallback((s: State) => (botId ? s.memoryLists[botId] : undefined), [botId]));

/** Whether bots can remember here (null while the API is asked). */
export const useMemoryStatus = () => useStore(useCallback((s: State) => s.memoryStatus, []));
/** The org's memory key (Settings → Memory). */
/** Who may check bots' work (Settings → Models & keys); `actions.loadCheckers` fills it. */
export const useCheckers = () => useStore(useCallback((s: State) => s.checkers, []));
/** Whether this reply is the newest in its chat whose receipt offers another company's AI: BotDesk asks once, there. */
export const useIsNewestOffer = ({ id, threadId }: Message) =>
  useStore(
    useCallback(
      (s: State) => s.messages.findLast((m) => m.threadId === threadId && m.parts.some((p) => p.type === "receipt" && p.offer))?.id === id,
      [id, threadId],
    ),
  );

/** LangSmith tracing (Settings → Models & keys); `actions.loadTracing` fills it. */
export const useTracing = () => useStore(useCallback((s: State) => s.tracing, []));
export const useMemoryKey = () => useStore(useCallback((s: State) => s.memoryKey, []));
/** Where the org keeps bots' files (Settings → Computers). */
export const useFileStorage = () => useStore(useCallback((s: State) => s.storage, []));
/** Where the org's bots' browsers run (Settings → Computers). */
export const useBrowserProvider = () => useStore(useCallback((s: State) => s.browserProvider, []));
/** Whether voice input works for you (ADR 0021); `actions.loadVoice` fills it. */
export const useVoice = () => useStore(useCallback((s: State) => s.voice, []));
/** Who rents the org's cloud computers (Settings → Computers). */
export const useComputerProvider = () => useStore(useCallback((s: State) => s.computerProvider, []));
/** A cloud bot's computer as last seen; undefined until `actions.loadComputer` has started. */
export const useCloudComputer = (botId?: string) =>
  useStore(useCallback((s: State) => (botId ? s.computers[botId] : undefined), [botId]));
/** A bot's browser as last seen; undefined until `actions.loadBrowser` has started. */
export const useBotBrowser = (botId?: string) =>
  useStore(useCallback((s: State) => (botId ? s.browsers[botId] : undefined), [botId]));
/** A bot's files as last loaded ("": the shared folder's); undefined until `actions.loadFiles` has started. */
export const useFileList = (botId?: string) =>
  useStore(useCallback((s: State) => (botId === undefined ? undefined : s.fileLists[botId]), [botId]));

/** Where the picture of the bot's browser window is, for an approval that has one (`hasPicture`). */
export const useApprovalPictureUrl = (approvalId: string) =>
  useStore(useCallback((s: State) => (isDemo(s) ? (mock.approvalPictures[approvalId] ?? "") : approvalApi.pictureUrl(s.org.id, approvalId)), [approvalId]));

/**
 * Where a file in a message opens: its bytes on the API (the session cookie goes with them). In the
 * demo, the blob: URL it got in memory; the demo's own files get theirs the first time they're shown,
 * as in the Files tab. "" when there's nothing to open (a file since deleted, or in tests).
 */
export function useFileUrl({ fileId, botId }: Pick<FilePart, "fileId" | "botId">): string {
  const folder = botId ?? "";
  const url = useStore(
    useCallback(
      (s: State) => (isDemo(s) ? (s.fileLists[folder]?.items.find((f) => f.id === fileId)?.url ?? "") : fileApi.contentUrl(s.org.id, fileId)),
      [fileId, folder],
    ),
  );
  useEffect(() => {
    if (!url && isDemoMode()) void fileActions.loadFiles(folder);
  }, [url, folder]);
  return url;
}

/** Where to download it from, also when the browser could show it. */
export function useFileDownloadUrl(part: Pick<FilePart, "fileId" | "botId">): string {
  const url = useFileUrl(part);
  return useStore(useCallback((s: State) => (isDemo(s) ? url : fileApi.downloadUrl(s.org.id, part.fileId)), [url, part.fileId]));
}

/* Whole-collection hooks for the app pages (marketplace, settings, approvals…). */
export const useBots = () => useStore(useCallback((s: State) => s.bots, []));
export const useBotsLoading = () => useStore(useCallback((s: State) => s.botsLoading, []));
export const useUsers = () => useStore(useCallback((s: State) => s.users, []));
export const useInvitations = () => useStore(useCallback((s: State) => s.invitations, []));
export const useModels = () => useStore(useCallback((s: State) => s.models, []));
export const useModelProviders = () => useStore(useCallback((s: State) => s.modelProviders, []));
/** My keys in the current org; null until loaded (`actions.loadMyKeys`). */
export const useMyKeys = () => useStore(useCallback((s: State) => s.myKeys, []));
/** What a bot without a model of its own uses today, when you ask it; null when there's nothing to use. */
export const useDefaultModel = () => useStore(useCallback((s: State) => (isDemoMode() ? demoDefaultModel(s) : s.defaultModel), []));
/** Connected providers whose models couldn't be listed just now. */
export const useModelProblems = () => useStore(useCallback((s: State) => s.modelProblems, []));
/** API only: true while providers and models are on their way. */
export const useModelsLoading = () => useStore(useCallback((s: State) => s.modelsLoading, []));
export const useSlashCommands = () => useStore(useCallback((s: State) => s.slashCommands, []));
export const useTemplates = () => useStore(useCallback((s: State) => s.templates.items, []));
/** The marketplace with whether it has loaded (API), for a loading or error state. */
export const useTemplateList = () => useStore(useCallback((s: State) => s.templates, []));
export const useRoutines = () => useStore(useCallback((s: State) => s.routines, []));
export const useSkills = () => useStore(useCallback((s: State) => s.skills, []));
export const useBotWebhooks = (botId: string) => useStore(useCallback((s: State) => s.webhooks[botId] as WebhookList | undefined, [botId]));
export const useRoutine = (routineId?: string) =>
  useStore(useCallback((s: State) => s.routines.find((r) => r.id === routineId), [routineId]));
export const useFollowUp = (followUpId: string) =>
  useStore(useCallback((s: State) => s.followUps.find((f) => f.id === followUpId), [followUpId]));
/** Its chat has loaded without it: it went with its bot, or the API is from before follow-ups. */
export const useIsFollowUpGone = (followUpId: string, threadId: string) =>
  useStore(useCallback((s: State) => s.followUpsLoaded.has(threadId) && !s.followUps.some((f) => f.id === followUpId), [followUpId, threadId]));
/** The waiting ones, soonest first: every chat's, or one bot's. */
export function useWaitingFollowUps(botId?: string): FollowUp[] {
  const all = useStore(useCallback((s: State) => s.followUps, []));
  return useMemo(
    () => all.filter((f) => f.status === "waiting" && (!botId || f.botId === botId)).toSorted((a, b) => Date.parse(a.dueAt) - Date.parse(b.dueAt)),
    [all, botId],
  );
}
export const useLesson = (lessonId: string) =>
  useStore(useCallback((s: State) => s.lessons.find((lesson) => lesson.id === lessonId), [lessonId]));
/** Its chat's lessons came without it: it went with the person who was asked. */
export const useIsLessonGone = (lessonId: string, threadId: string) =>
  useStore(useCallback((s: State) => s.lessonsLoaded.has(threadId) && !s.lessons.some((lesson) => lesson.id === lessonId), [lessonId, threadId]));
/** What a bot was taught; undefined until `loadBotLessons` asks for it. */
export const useBotLessons = (botId: string) => useStore(useCallback((s: State) => s.botLessons[botId] as BotLessonsLoad | undefined, [botId]));
export const useOffer = (offerId: string) =>
  useStore(useCallback((s: State) => s.offers.find((offer) => offer.id === offerId), [offerId]));
/** Its chat's offers came without it: it went with its bot, or it's somebody else's. */
export const useIsOfferGone = (offerId: string, threadId: string) =>
  useStore(useCallback((s: State) => (isDemoMode() || s.offersLoaded.has(threadId)) && !s.offers.some((offer) => offer.id === offerId), [offerId, threadId]));
/** API only: true while the org's routines are on their way. */
export const useRoutinesLoading = () => useStore(useCallback((s: State) => s.routinesLoading, []));
export const useUsage = () => useStore(useCallback((s: State) => s.usage, []));
export const useUsageLoading = () => useStore(useCallback((s: State) => s.usageLoading, []));
export const useConnectors = () => useStore(useCallback((s: State) => s.connectors, []));
export const usePlugins = () => useStore(useCallback((s: State) => s.plugins, []));
export const useConnections = () => useStore(useCallback((s: State) => s.connections, []));
/** Connect apps on the API: the server's connectors, as last loaded with `actions.loadConnections`. */
export const useServerConnectors = () => useStore(useCallback((s: State) => s.serverConnectors, []));
/** Connect apps: the organization's MCP servers, as last loaded with `actions.loadMcpServers`. */
export const useMcpServers = () => useStore(useCallback((s: State) => s.mcpServers, []));

/** The apps connected by their API, as last loaded with `actions.loadOwnApis`. */
export const useOwnApis = () => useStore(useCallback((s: State) => s.ownApis, []));

/** Their names by plugin, for what a bot did in one ("Read from Acme shop"). */
export function useOwnApiNames(): Record<string, string> {
  const { items } = useOwnApis();
  return useMemo(() => Object.fromEntries(items.map((a) => [a.pluginId, a.name])), [items]);
}
/**
 * Where providers send people back after signing in: the redirect URI an admin gives an OAuth app
 * they create. The API's own (`{API_PUBLIC_URL}/api/v1/oauth/callback`, from GET /auth/options, which
 * may differ from the address this app calls it at); until it answers, or if it can't be reached, a
 * guess from that address.
 */
export function useOAuthCallbackUrl(): string {
  return useSyncExternalStore(subscribeSignUpMode, () => signUpMode.callbackUrl ?? guessedCallbackUrl(), guessedCallbackUrl);
}

function guessedCallbackUrl(): string {
  const base = apiBaseUrl() || (typeof window === "undefined" ? "" : window.location.origin);
  return `${base}/api/v1/oauth/callback`;
}
/** Accounts connected to connectors that you may see (yours, the bots', the organization's). */
export const useAccountConnections = () => useStore(useCallback((s: State) => s.accounts, []));
/** A bot's Tools tab, as last loaded with `actions.loadBotTools`; undefined until then. */
/** Every bot's Tools that are loaded, by bot id. */
export const useAllBotTools = () => useStore(useCallback((s: State) => s.botTools, []));
export const useBotTools = (botId: string) => useStore(useCallback((s: State) => s.botTools[botId], [botId]));

/** Every approval, waiting ones first, then newest first. */
/** How far back the Approvals page's history has loaded (one bot's, with `botId`). The demo has it all. */
export const useApprovalHistory = (botId?: string): ApprovalHistory | undefined =>
  useStore(useCallback((s: State) => (isDemo(s) ? DEMO_HISTORY : s.approvalHistory[botId ?? ALL_APPROVALS]), [botId]));
const DEMO_HISTORY: ApprovalHistory = { hasMore: false, loading: false };

export const useApprovals = () =>
  useStore(
    useCallback(
      (s: State) =>
        [...s.approvals].sort(
          (a, b) => Number(b.status === "pending") - Number(a.status === "pending") || b.requestedAt.localeCompare(a.requestedAt),
        ),
      [],
    ),
  );

/** Display name for whoever wrote a message or is in a thread. */
export const useParticipantName = (p?: Participant | { type: "system"; id: "system" }) =>
  useStore(
    useCallback(
      (s: State) => {
        if (!p || p.type === "system") return "BotDesk";
        if (p.type === "bot") return s.bots.find((b) => b.id === p.id)?.name ?? "Unknown bot";
        return s.users.find((u) => u.id === p.id)?.name ?? "Unknown member";
      },
      [p],
    ),
  );
