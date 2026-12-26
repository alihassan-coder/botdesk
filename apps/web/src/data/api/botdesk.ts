import type { PushAddress } from "@/lib/push";
import type { BrowserInput, ComputerInput, Delivery, LessonAnswer, MySlack, PushKinds, PushSettings, SlackKeys, SlackTeam, TracingInput } from "../types";
import { ApiError, apiBaseUrl, apiFetch, apiFetchBlob } from "./client";
import {
  RUN_EVENT_KINDS,
  type ApiApproval,
  type ApiApprovalStatus,
  type ApiAwayReport,
  type ApiDailyEmail,
  type ApiBotTrust,
  type ApiDecision,
  type ApiDesktop,
  type ApiNewDesktop,
  type ApiLinkCode,
  type ApiBot,
  type ApiBotInput,
  type ApiBotTools,
  type ApiBrowser,
  type ApiBrowserProvider,
  type ApiBrowserProviderInput,
  type ApiComputer,
  type ApiComputerActivity,
  type ApiComputerProvider,
  type ApiConnection,
  type ApiConnectionOwner,
  type ApiConnector,
  type ApiInvitation,
  type ApiMcpServer,
  type ApiMcpServerAdded,
  type ApiMcpServerInput,
  type ApiMcpToolChoice,
  type ApiOwnApi,
  type ApiOwnApiInput,
  type ApiOwnApiTest,
  type ApiFile,
  type ApiMemory,
  type ApiMemoryKey,
  type ApiMemoryStatus,
  type ApiStorage,
  type ApiStorageInput,
  type ApiMe,
  type ApiCheckers,
  type ApiMember,
  type ApiMessage,
  type ApiUsage,
  type ApiModelList,
  type ApiModelProvider,
  type ApiNewInvitation,
  type ApiOrg,
  type ApiPlugin,
  type ApiProviderKeyInput,
  type ApiProviderTest,
  type ApiRetentionDays,
  type ApiRole,
  type ApiBotLessons,
  type ApiFollowUp,
  type ApiLesson,
  type ApiOffer,
  type ApiRoutine,
  type ApiRoutineInput,
  type ApiFoundSkill,
  type ApiWebhook,
  type ApiSkill,
  type ApiSkillDetail,
  type ApiSkillPreview,
  type ApiRun,
  type ApiRunEvent,
  type ApiSecurityLevel,
  type ApiSentMessage,
  type ApiSlashCommand,
  type ApiTemplate,
  type ApiThread,
  type ApiThreadRuns,
  type ApiTracing,
  type ApiTranscription,
  type ApiUndoAnswer,
  type ApiVoice,
} from "./types";

/** Every API route the web app uses, one plain function each. Only store.ts calls these. */

export const authApi = {
  /** Public: whether sign-up is open, invite-only or closed on this server. */
  /** `oauthCallbackUrl` is missing from APIs before 2026-11-27. */
  options: () => apiFetch<{ signUpMode: "open" | "invite-only" | "closed"; oauthCallbackUrl?: string }>("/api/v1/auth/options"),
  /** `inviteToken` (from an invite link): join that organization instead of getting your own. */
  signUp: (input: { name: string; email: string; password: string; inviteToken?: string }) =>
    apiFetch<ApiMe>("/api/v1/auth/sign-up", { method: "POST", body: input }),
  signIn: (email: string, password: string) =>
    apiFetch<ApiMe>("/api/v1/auth/sign-in", { method: "POST", body: { email, password } }),
  signOut: () => apiFetch<void>("/api/v1/auth/sign-out", { method: "POST" }),
  me: () => apiFetch<ApiMe>("/api/v1/auth/me"),
  forgotPassword: (email: string) =>
    apiFetch<{ message: string }>("/api/v1/auth/forgot-password", { method: "POST", body: { email } }),
  /** Set a new password from an emailed reset link. Works once; signs out every device. */
  resetPassword: (token: string, password: string) =>
    apiFetch<{ message: string }>("/api/v1/auth/reset-password", { method: "POST", body: { token, password } }),
  /** Change your name or @handle. */
  updateProfile: (patch: { name?: string; handle?: string; timezone?: string }) => apiFetch<ApiMe>("/api/v1/auth/me", { method: "PATCH", body: patch }),
  /** Keeps you signed in here and signs out your other devices. */
  changePassword: (currentPassword: string, newPassword: string) =>
    apiFetch<{ message: string }>("/api/v1/auth/change-password", { method: "POST", body: { currentPassword, newPassword } }),
};

export const orgApi = {
  /** A new organization; whoever creates it owns it. Without a slug, one is made from the name. */
  create: (input: { name: string; slug?: string }) => apiFetch<ApiOrg>("/api/v1/orgs", { method: "POST", body: input }),
  /**
   * `monthlyBudgetUsd`: null removes the limit. `maxSecurityLevel`: the ceiling for every bot;
   * lowering it below the default lowers the default too. `historyRetentionDays`: null keeps messages
   * forever (left out, it stays as it is). `defaultModelId`: null lets BotDesk pick. Owners and admins only.
   */
  update: (
    orgId: string,
    patch: {
      name?: string;
      slug?: string;
      monthlyBudgetUsd?: number | null;
      defaultSecurityLevel?: ApiSecurityLevel;
      maxSecurityLevel?: ApiSecurityLevel;
      historySummaries?: boolean;
      historyRetentionDays?: ApiRetentionDays | null;
      defaultModelId?: string | null;
    },
  ) =>
    apiFetch<ApiOrg>(`/api/v1/orgs/${orgId}`, { method: "PATCH", body: patch }),
  checkers: (orgId: string) => apiFetch<ApiCheckers>(`/api/v1/orgs/${orgId}/checkers`),
  /** Let one AI company check bots' work, or stop it. Owners and admins only. */
  answerChecker: (orgId: string, reader: string, allowed: boolean) =>
    apiFetch<ApiCheckers>(`/api/v1/orgs/${orgId}/checkers`, { method: "POST", body: { reader, allowed } }),
  members: (orgId: string) => apiFetch<ApiMember[]>(`/api/v1/orgs/${orgId}/members`),
  changeRole: (orgId: string, userId: string, role: ApiRole) =>
    apiFetch<ApiMember>(`/api/v1/orgs/${orgId}/members/${userId}`, { method: "PATCH", body: { role } }),
  /** Remove someone, or leave the org when it's your own id. */
  removeMember: (orgId: string, userId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/members/${userId}`, { method: "DELETE" }),
};

export const inviteApi = {
  list: (orgId: string) => apiFetch<ApiInvitation[]>(`/api/v1/orgs/${orgId}/invitations`),
  create: (orgId: string, invite: { email: string; role: "admin" | "member" }) =>
    apiFetch<ApiNewInvitation>(`/api/v1/orgs/${orgId}/invitations`, { method: "POST", body: invite }),
  revoke: (orgId: string, invitationId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/invitations/${invitationId}`, { method: "DELETE" }),
  /** Join the org the invite is for; must be signed in with the invited email. */
  accept: (token: string) => apiFetch<ApiOrg>("/api/v1/invitations/accept", { method: "POST", body: { token } }),
};

export const botApi = {
  list: (orgId: string) => apiFetch<ApiBot[]>(`/api/v1/orgs/${orgId}/bots`),
  /** Only the name is required; the API has defaults for the rest. */
  create: (orgId: string, bot: Partial<ApiBotInput>) => apiFetch<ApiBot>(`/api/v1/orgs/${orgId}/bots`, { method: "POST", body: bot }),
  /** Only the fields you send change. A new name gets a matching @handle. */
  update: (orgId: string, botId: string, patch: Partial<ApiBotInput>) =>
    apiFetch<ApiBot>(`/api/v1/orgs/${orgId}/bots/${botId}`, { method: "PATCH", body: patch }),
  /** Owners and admins only. */
  remove: (orgId: string, botId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}`, { method: "DELETE" }),
};

/** The marketplace: the same templates for every organization on this server. */
/** Slash commands: the API owns the list, so every app offers the same ones. */
export const slashCommandApi = {
  list: (orgId: string) => apiFetch<ApiSlashCommand[]>(`/api/v1/orgs/${orgId}/slash-commands`),
};

export const templateApi = {
  list: () => apiFetch<ApiTemplate[]>("/api/v1/templates"),
  /** Creates the template's bot (its instructions, Tools and starting level are the API's call). Open its DM next. */
  hire: (orgId: string, templateId: string) =>
    apiFetch<ApiBot>(`/api/v1/orgs/${orgId}/templates/${templateId}/hire`, { method: "POST" }),
};

export const threadApi = {
  /** Your chats in this organization, most recent first. */
  list: (orgId: string) => apiFetch<ApiThread[]>(`/api/v1/orgs/${orgId}/threads`),
  /** Your chat with a bot: the existing one, or a new one. */
  openDm: (orgId: string, botId: string) => apiFetch<ApiThread>(`/api/v1/orgs/${orgId}/threads/dm`, { method: "POST", body: { botId } }),
  /** A group with you plus the bots and people you pick; they must all be in the org. `leadBotId`
   *  (one of `botIds`) answers messages that mention no bot; left out, the first bot picked leads. */
  createGroup: (orgId: string, group: { title: string; botIds: string[]; userIds: string[]; leadBotId?: string }) =>
    apiFetch<ApiThread>(`/api/v1/orgs/${orgId}/threads/groups`, { method: "POST", body: group }),
  /** Change a group's lead (one of its bots), or clear it with null. Its creator, owners and admins may. */
  setLead: (orgId: string, threadId: string, botId: string | null) =>
    apiFetch<ApiThread>(`/api/v1/orgs/${orgId}/threads/${threadId}/lead`, { method: "PUT", body: { botId } }),
  /** Rename a group (its creator, owners and admins). */
  rename: (orgId: string, threadId: string, title: string) =>
    apiFetch<ApiThread>(`/api/v1/orgs/${orgId}/threads/${threadId}`, { method: "PATCH", body: { title } }),
  /** Add people and bots of the org to a group (its creator, owners and admins). */
  addParticipants: (orgId: string, threadId: string, add: { userIds: string[]; botIds: string[] }) =>
    apiFetch<ApiThread>(`/api/v1/orgs/${orgId}/threads/${threadId}/participants`, { method: "POST", body: add }),
  /** Remove a person or a bot from a group. Removing the lead bot clears the lead. */
  removeParticipant: (orgId: string, threadId: string, type: "user" | "bot", id: string) =>
    apiFetch<ApiThread>(`/api/v1/orgs/${orgId}/threads/${threadId}/participants/${type}/${id}`, { method: "DELETE" }),
  /** You've read the chat up to now: its unread count drops to 0. */
  markRead: (orgId: string, threadId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/threads/${threadId}/read`, { method: "POST" }),
  /** Oldest first. For older ones, pass the first message's createdAt as `before` and its id as `beforeId`. */
  messages: (orgId: string, threadId: string, { limit, before, beforeId }: { limit: number; before?: string; beforeId?: string }) => {
    const query = new URLSearchParams({ limit: String(limit), ...(before ? { before } : {}), ...(before && beforeId ? { beforeId } : {}) });
    return apiFetch<ApiMessage[]>(`/api/v1/orgs/${orgId}/threads/${threadId}/messages?${query}`);
  },
  /**
   * Who replies: see ADR 0009 (a DM's bot and guests, a group's mentioned bots or lead). Replies arrive on the event stream.
   * `attachments`: up to 10 uploaded files by id (a DM: the bot's own or shared ones; a group: shared ones); text may then be empty.
   */
  /**
   * `delivery` while a bot is working (ADR 0022): "now", it reads the message at its next step;
   * "queue" (the default), it answers after it finishes.
   */
  send: (orgId: string, threadId: string, text: string, attachments: string[] = [], delivery?: Delivery) =>
    apiFetch<ApiSentMessage>(`/api/v1/orgs/${orgId}/threads/${threadId}/messages`, {
      method: "POST",
      body: { text, ...(attachments.length > 0 ? { attachments } : {}), ...(delivery === "now" ? { delivery } : {}) },
    }),

  /** The chat's runs that haven't finished (queued, running or paused), and where its event stream is. */
  activeRuns: (orgId: string, threadId: string) =>
    apiFetch<ApiThreadRuns>(`/api/v1/orgs/${orgId}/threads/${threadId}/runs?active=true`),

  /**
   * Live updates for one chat (Server-Sent Events), after event `after` (a `lastEventId`
   * from activeRuns), or from now on without it. If the connection drops, the browser
   * reconnects by itself and the API resumes after the last event it saw (the
   * Last-Event-ID header). Returns a function that closes the stream.
   */
  follow(orgId: string, threadId: string, onEvent: (event: ApiRunEvent) => void, after?: number): () => void {
    const query = after === undefined ? "" : `?after=${after}`;
    const source = new EventSource(`${apiBaseUrl()}/api/v1/orgs/${orgId}/threads/${threadId}/events${query}`, { withCredentials: true });
    const handle = (message: MessageEvent<string>) => {
      try {
        onEvent(JSON.parse(message.data) as ApiRunEvent);
      } catch {
        // A line we can't read: skip it rather than break the chat.
      }
    };
    for (const kind of RUN_EVENT_KINDS) source.addEventListener(kind, handle);
    return () => source.close();
  },
};

export const approvalApi = {
  /**
   * Approvals in chats you're in, newest first (`limit`, at most 100). For older ones, pass the last
   * one's `requestedAt` as `before` and its `id` as `beforeId`.
   */
  list: (
    orgId: string,
    filter: { status?: ApiApprovalStatus | "all"; botId?: string; threadId?: string; limit?: number; before?: string; beforeId?: string } = {},
  ) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filter)) if (value !== undefined && value !== "") query.set(key, String(value));
    return apiFetch<ApiApproval[]>(`/api/v1/orgs/${orgId}/approvals?${query}`);
  },
  get: (orgId: string, approvalId: string) => apiFetch<ApiApproval>(`/api/v1/orgs/${orgId}/approvals/${approvalId}`),
  /** The bot's browser window as it was when it asked: 403 unless you may decide it (ADR 0064). */
  pictureUrl: (orgId: string, approvalId: string) => `${apiBaseUrl()}/api/v1/orgs/${orgId}/approvals/${approvalId}/picture`,
  /** Decides once: 409 if someone already did (or it expired), 400 if edited args don't fit the tool or the rule to remember can't be saved. */
  decide: (orgId: string, approvalId: string, decision: ApiDecision) =>
    apiFetch<ApiApproval>(`/api/v1/orgs/${orgId}/approvals/${approvalId}/decide`, { method: "POST", body: decision }),
  /** Owners, admins and whoever saved it: 403 for anyone else, 404 once it's gone. */
  removeRule: (orgId: string, botId: string, ruleId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/approval-rules/${ruleId}`, { method: "DELETE" }),
  /** A bot's record: what it does by itself, what it's earning, what it always asks for (ADR 0041). */
  trust: (orgId: string, botId: string) => apiFetch<ApiBotTrust>(`/api/v1/orgs/${orgId}/bots/${botId}/trust`),
  /** Answer what a bot asks, or give back what it lost ("yes"). Once: 409 if someone did first, or one of these was wrong meanwhile. */
  answerPromotion: (orgId: string, botId: string, promotionId: string, answer: "yes" | "not-yet" | "never") =>
    apiFetch<ApiBotTrust>(`/api/v1/orgs/${orgId}/bots/${botId}/trust/${promotionId}`, { method: "POST", body: { answer } }),
};

export const healthApi = {
  /** True only when the API says no worker is running, so no reply can start. Throws when it can't tell. */
  async workerStopped(): Promise<boolean> {
    try {
      await apiFetch("/api/v1/health/worker");
      return false;
    } catch (error) {
      if (error instanceof ApiError && error.code === "worker_stopped") return true;
      throw error;
    }
  },
};

export const runApi = {
  get: (orgId: string, runId: string) => apiFetch<ApiRun>(`/api/v1/orgs/${orgId}/runs/${runId}`),
  /** The Stop button: a queued or paused run stops at once, a running one within moments. */
  cancel: (orgId: string, runId: string) => apiFetch<unknown>(`/api/v1/orgs/${orgId}/runs/${runId}/cancel`, { method: "POST" }),
  /** It was done / It wasn't done, for a run that needs attention: the run then carries on. */
  resolve: (orgId: string, runId: string, outcome: "done" | "not_done") =>
    apiFetch<unknown>(`/api/v1/orgs/${orgId}/runs/${runId}/resolve`, { method: "POST", body: { outcome } }),
  /** Continue, on a run that stopped at its limit: it goes on from where it stopped. 409 if the chat moved on. */
  continue: (orgId: string, runId: string) => apiFetch<unknown>(`/api/v1/orgs/${orgId}/runs/${runId}/continue`, { method: "POST" }),
  /** Try again, on a run that failed or was stopped: the run that answers now (this one, or a new one). 409 if the
   *  chat moved on (code "send_instead"), or if starting over would do again what it already did. */
  retry: (orgId: string, runId: string) => apiFetch<ApiRun>(`/api/v1/orgs/${orgId}/runs/${runId}/retry`, { method: "POST" }),
  /** Use another model, for a local turn that waits (ADR 0040): another local agent or a provider's model takes the work over. Its requester only. */
  switchLocalTurn: (orgId: string, runId: string, modelId: string) =>
    apiFetch<unknown>(`/api/v1/orgs/${orgId}/runs/${runId}/local-turn/switch`, { method: "POST", body: { modelId } }),
  /** Carry on, for a local turn that asks before it takes more of a plan (ADR 0040). Its requester only. */
  carryOnLocalTurn: (orgId: string, runId: string) =>
    apiFetch<unknown>(`/api/v1/orgs/${orgId}/runs/${runId}/local-turn/carry-on`, { method: "POST" }),
  /** Your message waiting its turn: the bot working in the chat reads it at its next step (ADR 0022). */
  sendNow: (orgId: string, runId: string) => apiFetch<unknown>(`/api/v1/orgs/${orgId}/runs/${runId}/send-now`, { method: "POST" }),
};

/** Connect apps: the plugins the server loaded. */
export const pluginApi = {
  /** The plugins this server loaded, with each tool's risk. Any member. */
  list: (orgId: string) => apiFetch<ApiPlugin[]>(`/api/v1/orgs/${orgId}/plugins`),
};

/** Connect apps: connectors, the accounts connected to them, and which plugins each bot uses. */
export const connectionApi = {
  connectors: (orgId: string) => apiFetch<ApiConnector[]>(`/api/v1/orgs/${orgId}/connectors`),
  /** The connections you may see: yours, the bots' and the organization's. */
  list: (orgId: string) => apiFetch<ApiConnection[]>(`/api/v1/orgs/${orgId}/connections`),
  /** The provider's sign-in page to send the browser to; it comes back through the API's callback. */
  startOAuth: (orgId: string, input: ApiConnectionOwner & { connectorId: string; access?: string }) =>
    apiFetch<{ authorizeUrl: string }>(`/api/v1/orgs/${orgId}/connections/oauth/start`, { method: "POST", body: input }),
  /** The key goes in once and never comes back out. */
  connectApiKey: (orgId: string, input: ApiConnectionOwner & { connectorId: string; accountLabel: string; apiKey: string }) =>
    apiFetch<ApiConnection>(`/api/v1/orgs/${orgId}/connections`, { method: "POST", body: input }),
  /** Forgets the credential (and revokes it at the provider). */
  disconnect: (orgId: string, connectionId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/connections/${connectionId}`, { method: "DELETE" }),
  botTools: (orgId: string, botId: string) => apiFetch<ApiBotTools>(`/api/v1/orgs/${orgId}/bots/${botId}/tools`),
  /** Only the plugins sent change. */
  setBotTools: (orgId: string, botId: string, plugins: { pluginId: string; enabled: boolean; connectionId: string | null }[]) =>
    apiFetch<ApiBotTools>(`/api/v1/orgs/${orgId}/bots/${botId}/tools`, { method: "PUT", body: { plugins } }),
  /** Switch a plugin's trigger ("new_email") on for you, or off. Returns the bot's tools. */
  setBotTrigger: (orgId: string, botId: string, pluginId: string, trigger: string, enabled: boolean) =>
    apiFetch<ApiBotTools>(`/api/v1/orgs/${orgId}/bots/${botId}/tools/${pluginId}/triggers/${trigger}`, { method: "PUT", body: { enabled } }),
};

/** An organization's MCP servers (ADR 0012). Every member lists; owners and admins change. */
export const mcpApi = {
  list: (orgId: string) => apiFetch<ApiMcpServer[]>(`/api/v1/orgs/${orgId}/mcp-servers`),
  /** Connects, lists the tools and saves them. Keys and client secrets go in once and never come back out.
   * A server that wants a sign-in comes back with `authorizeUrl`. */
  add: (orgId: string, input: ApiMcpServerInput) =>
    apiFetch<ApiMcpServerAdded>(`/api/v1/orgs/${orgId}/mcp-servers`, { method: "POST", body: input }),
  /** Lists the tools again; changed and new ones wait for the review. */
  refresh: (orgId: string, serverId: string) =>
    apiFetch<ApiMcpServer>(`/api/v1/orgs/${orgId}/mcp-servers/${serverId}/refresh`, { method: "POST" }),
  /** The review screen's save: approve these tools as they are, on or off, at these risks. 409 if they changed since `toolsHash`. */
  reviewTools: (orgId: string, serverId: string, body: { toolsHash: string; tools: ApiMcpToolChoice[]; ownAppOnly: boolean }) =>
    apiFetch<ApiMcpServer>(`/api/v1/orgs/${orgId}/mcp-servers/${serverId}/tools`, { method: "PUT", body }),
  /** Sign in (or reconnect) the organization's OAuth sign-in: where to send the browser. */
  signIn: (orgId: string, serverId: string) =>
    apiFetch<{ authorizeUrl: string }>(`/api/v1/orgs/${orgId}/mcp-servers/${serverId}/sign-in`, { method: "POST" }),
  remove: (orgId: string, serverId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/mcp-servers/${serverId}`, { method: "DELETE" }),
};

/** Apps connected by the address of their API (ADR 0060). Every member lists; owners and admins change. The key goes in once and never comes back out. */
export const ownApiApi = {
  list: (orgId: string) => apiFetch<ApiOwnApi[]>(`/api/v1/orgs/${orgId}/own-apis`),
  add: (orgId: string, input: ApiOwnApiInput) => apiFetch<ApiOwnApi>(`/api/v1/orgs/${orgId}/own-apis`, { method: "POST", body: input }),
  change: (orgId: string, apiId: string, input: ApiOwnApiInput) =>
    apiFetch<ApiOwnApi>(`/api/v1/orgs/${orgId}/own-apis/${apiId}`, { method: "PUT", body: input }),
  /** Asks it once and saves nothing. `apiId`: the one being edited, whose saved key is used when none is given. */
  test: (orgId: string, input: ApiOwnApiInput & { apiId?: string; path?: string }) =>
    apiFetch<ApiOwnApiTest>(`/api/v1/orgs/${orgId}/own-apis/test`, { method: "POST", body: input }),
  refresh: (orgId: string, apiId: string) => apiFetch<ApiOwnApi>(`/api/v1/orgs/${orgId}/own-apis/${apiId}/refresh`, { method: "POST" }),
  remove: (orgId: string, apiId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/own-apis/${apiId}`, { method: "DELETE" }),
};

export const usageApi = {
  /** Daily totals for the last `days` UTC days, this month's total, and every bot's spend. Any member. */
  org: (orgId: string, days = 14) => apiFetch<ApiUsage>(`/api/v1/orgs/${orgId}/usage?days=${days}`),
};

/** Settings → Models & keys. Everyone may read; owners and admins change keys. Keys go in, never come back out. */
export const modelApi = {
  providers: (orgId: string) => apiFetch<ApiModelProvider[]>(`/api/v1/orgs/${orgId}/providers`),
  /** Checked live before it's saved; a key that doesn't work comes back as a 400 saying why. "custom" adds a new server. */
  saveKey: (orgId: string, providerId: string, input: ApiProviderKeyInput) =>
    apiFetch<ApiModelProvider>(`/api/v1/orgs/${orgId}/providers/${providerId}`, { method: "PUT", body: input }),
  testKey: (orgId: string, providerId: string) =>
    apiFetch<ApiProviderTest>(`/api/v1/orgs/${orgId}/providers/${providerId}/test`, { method: "POST" }),
  removeKey: (orgId: string, providerId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/providers/${providerId}`, { method: "DELETE" }),
  /** My keys: your own key per built-in provider in this org (last 4 characters only). Only you see them; they serve only your runs. */
  myKeys: (orgId: string) => apiFetch<ApiModelProvider[]>(`/api/v1/orgs/${orgId}/me/providers`),
  /** Any member; checked live before it's saved, like the org's keys. */
  saveMyKey: (orgId: string, providerId: string, apiKey: string) =>
    apiFetch<ApiModelProvider>(`/api/v1/orgs/${orgId}/me/providers/${providerId}`, { method: "PUT", body: { apiKey } }),
  /** Check your own saved key again (yours only; 404 if you have none). */
  testMyKey: (orgId: string, providerId: string) =>
    apiFetch<ApiProviderTest>(`/api/v1/orgs/${orgId}/me/providers/${providerId}/test`, { method: "POST" }),
  removeMyKey: (orgId: string, providerId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/me/providers/${providerId}`, { method: "DELETE" }),
  /** Every connected provider's models, live (cached ~10 minutes on the API unless `refresh`), as your runs reach them: your own key first. */
  models: (orgId: string, refresh = false) =>
    apiFetch<ApiModelList>(`/api/v1/orgs/${orgId}/models${refresh ? "?refresh=true" : ""}`),
};

/** Bots' files and where the organization keeps them (ADR 0017). Any member reads, uploads and deletes files. */
export const fileApi = {
  storage: (orgId: string) => apiFetch<ApiStorage>(`/api/v1/orgs/${orgId}/storage`),
  /** Owners and admins. Checked with a live write, read and delete first (it can take a few seconds); a 400 says why it didn't work. */
  chooseStorage: (orgId: string, input: ApiStorageInput) =>
    apiFetch<ApiStorage>(`/api/v1/orgs/${orgId}/storage`, { method: "PUT", body: input }),
  /** A bot's files by path; without `botId`, the shared ones. */
  list: (orgId: string, botId?: string) =>
    apiFetch<ApiFile[]>(`/api/v1/orgs/${orgId}/files${botId ? `?botId=${encodeURIComponent(botId)}` : ""}`),
  /**
   * Into the bot's folder (the shared one without `botId`), at `path` or else the file's name. Saving
   * the same path again replaces it, unless `keepBoth`: then the API picks a free name ("q3 (2).pdf").
   */
  upload: (orgId: string, file: File, botId?: string, path?: string, keepBoth = false) => {
    const form = new FormData();
    form.append("file", file);
    if (botId) form.append("botId", botId);
    if (path) form.append("path", path);
    if (keepBoth) form.append("keepBoth", "true");
    return apiFetch<ApiFile>(`/api/v1/orgs/${orgId}/files`, { method: "POST", body: form });
  },
  remove: (orgId: string, fileId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/files/${fileId}`, { method: "DELETE" }),
  /** The file's bytes, for a link or an <img>: the session cookie goes with it (same site). */
  contentUrl: (orgId: string, fileId: string) => `${apiBaseUrl()}/api/v1/orgs/${orgId}/files/${fileId}/content`,
  /** The same bytes, always as a download: a picture or a text would open in the browser otherwise. */
  downloadUrl: (orgId: string, fileId: string) => `${fileApi.contentUrl(orgId, fileId)}?download=true`,
};

/** Where the org's bots' browsers run (owners and admins choose), and a bot's browser (ADR 0017 §5): watch it and take over, for example to sign in. Any member. */
export const browserApi = {
  /** Where bots' browsers run: Local or a cloud provider. */
  provider: (orgId: string) => apiFetch<ApiBrowserProvider>(`/api/v1/orgs/${orgId}/browser-provider`),
  /** Owners and admins. A cloud provider is checked by starting and stopping a browser there (a few seconds); a 400 says why it didn't work. */
  chooseProvider: (orgId: string, input: ApiBrowserProviderInput) =>
    apiFetch<ApiBrowserProvider>(`/api/v1/orgs/${orgId}/browser-provider`, { method: "PUT", body: input }),
  state: (orgId: string, botId: string) => apiFetch<ApiBrowser>(`/api/v1/orgs/${orgId}/bots/${botId}/browser`),
  /** The screen now (JPEG), for an <img>: the session cookie goes with it. 400 when the browser isn't open. */
  screenUrl: (orgId: string, botId: string) => `${apiBaseUrl()}/api/v1/orgs/${orgId}/bots/${botId}/browser/screen`,
  /** A click (page pixels), text, a key, a scroll, or an address to open (which starts it). Answers the state; 400 says why it can't. */
  input: (orgId: string, botId: string, input: BrowserInput) =>
    apiFetch<ApiBrowser>(`/api/v1/orgs/${orgId}/bots/${botId}/browser/input`, { method: "POST", body: input }),
  /** Close it and forget every sign-in (its profile is deleted). */
  forget: (orgId: string, botId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/browser`, { method: "DELETE" }),
};

/**
 * Cloud computers (ADR 0020): the organization's provider and key (owners and admins change it), and
 * each cloud bot's own computer: start, stop, delete, watch its screen and take over. Any member.
 */
export const computerApi = {
  provider: (orgId: string) => apiFetch<ApiComputerProvider>(`/api/v1/orgs/${orgId}/computer-provider`),
  /** Checked live first; a key that doesn't work comes back as a 400 saying why. */
  chooseProvider: (orgId: string, input: { provider: "orgo"; apiKey: string }) =>
    apiFetch<ApiComputerProvider>(`/api/v1/orgs/${orgId}/computer-provider`, { method: "PUT", body: input }),
  /** Stops the bots' computers (best effort), then forgets the key. */
  removeProvider: (orgId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/computer-provider`, { method: "DELETE" }),
  state: (orgId: string, botId: string) => apiFetch<ApiComputer>(`/api/v1/orgs/${orgId}/bots/${botId}/computer`),
  /** Makes the computer on first use. */
  start: (orgId: string, botId: string) => apiFetch<ApiComputer>(`/api/v1/orgs/${orgId}/bots/${botId}/computer/start`, { method: "POST" }),
  stop: (orgId: string, botId: string) => apiFetch<ApiComputer>(`/api/v1/orgs/${orgId}/bots/${botId}/computer/stop`, { method: "POST" }),
  /** Deletes it at the provider, with everything on its disk. */
  remove: (orgId: string, botId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/computer`, { method: "DELETE" }),
  /** The bot's recent commands with their output (the Computer tab's terminal), oldest first. Only from chats you're in. */
  activity: (orgId: string, botId: string) => apiFetch<ApiComputerActivity>(`/api/v1/orgs/${orgId}/bots/${botId}/computer/activity`),
  /** The screen now, as a JPEG at the computer's own size. 409 when it isn't running. */
  screen: (orgId: string, botId: string, signal?: AbortSignal) => apiFetchBlob(`/api/v1/orgs/${orgId}/bots/${botId}/computer/screen`, signal),
  /** A click (screen pixels), text, a key or a scroll. */
  input: (orgId: string, botId: string, input: ComputerInput) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/computer/input`, { method: "POST", body: input }),
};

/** LangSmith tracing of bots' runs (ADR 0023). Any member reads it; owners and admins change it. */
export const tracingApi = {
  get: (orgId: string) => apiFetch<ApiTracing>(`/api/v1/orgs/${orgId}/tracing`),
  /** A new key is checked live with LangSmith first (a 400 says why it didn't work); an empty `apiKey` keeps the saved one. */
  save: (orgId: string, input: TracingInput) => apiFetch<ApiTracing>(`/api/v1/orgs/${orgId}/tracing`, { method: "PUT", body: input }),
  remove: (orgId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/tracing`, { method: "DELETE" }),
};

/** Voice input (ADR 0021): the best speech model your keys reach (your own key first). Any member. */
export const voiceApi = {
  status: (orgId: string) => apiFetch<ApiVoice>(`/api/v1/orgs/${orgId}/voice`),
  /** A recording (at most 25 MB) written down. `hint`: names in the chat, so they're spelled right. Never stored. */
  transcribe: (orgId: string, audio: Blob, hint: string) => {
    const form = new FormData();
    const extension = audio.type.includes("mp4") ? "mp4" : audio.type.includes("ogg") ? "ogg" : audio.type.includes("wav") ? "wav" : "webm";
    form.append("audio", audio, `voice.${extension}`);
    if (hint) form.append("hint", hint);
    return apiFetch<ApiTranscription>(`/api/v1/orgs/${orgId}/voice/transcriptions`, { method: "POST", body: form });
  },
};

/** What a bot remembers. Members see the bot's shared memories and their own DM ones. */
export const memoryApi = {
  status: (orgId: string) => apiFetch<ApiMemoryStatus>(`/api/v1/orgs/${orgId}/memory/status`),
  /** The organization's memory key (OpenAI or Gemini, used only for memory): its last 4 characters, never the key. Any member. */
  key: (orgId: string) => apiFetch<ApiMemoryKey>(`/api/v1/orgs/${orgId}/memory-key`),
  /** Owners and admins. Checked live first; a key that doesn't work comes back as a 400 saying why. */
  saveKey: (orgId: string, input: { provider: "openai" | "gemini"; apiKey: string }) =>
    apiFetch<ApiMemoryKey>(`/api/v1/orgs/${orgId}/memory-key`, { method: "PUT", body: input }),
  /** Owners and admins. Memory goes back to the server's key, if it has one. */
  removeKey: (orgId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/memory-key`, { method: "DELETE" }),
  /** Everything, newest first; or with a query, the closest matches first. */
  list: (orgId: string, botId: string, query = "") =>
    apiFetch<ApiMemory[]>(`/api/v1/orgs/${orgId}/bots/${botId}/memories${query ? `?q=${encodeURIComponent(query)}` : ""}`),
  correct: (orgId: string, botId: string, memoryId: string, text: string) =>
    apiFetch<ApiMemory>(`/api/v1/orgs/${orgId}/bots/${botId}/memories/${memoryId}`, { method: "PATCH", body: { text } }),
  forget: (orgId: string, botId: string, memoryId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/memories/${memoryId}`, { method: "DELETE" }),
  /** Owners and admins only: the bot forgets everything, from every chat. */
  forgetAll: (orgId: string, botId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/memories`, { method: "DELETE" }),
};

/** Follow-ups (ADR 0054): the times at which bots come back by themselves, in the chats you're in. */
export const followUpApi = {
  inChat: (orgId: string, threadId: string) => apiFetch<ApiFollowUp[]>(`/api/v1/orgs/${orgId}/follow-ups?threadId=${threadId}`),
  waiting: (orgId: string) => apiFetch<ApiFollowUp[]>(`/api/v1/orgs/${orgId}/follow-ups?waiting=true`),
  cancel: (orgId: string, followUpId: string) =>
    apiFetch<ApiFollowUp>(`/api/v1/orgs/${orgId}/follow-ups/${followUpId}/cancel`, { method: "POST" }),
  runNow: (orgId: string, followUpId: string) =>
    apiFetch<{ runId: string; threadId: string }>(`/api/v1/orgs/${orgId}/follow-ups/${followUpId}/run-now`, { method: "POST" }),
};

/** Lessons (ADR 0062): what people taught bots by correcting them. */
export const lessonApi = {
  inChat: (orgId: string, threadId: string) => apiFetch<ApiLesson[]>(`/api/v1/orgs/${orgId}/lessons?threadId=${threadId}`),
  ofBot: (orgId: string, botId: string) => apiFetch<ApiBotLessons>(`/api/v1/orgs/${orgId}/bots/${botId}/lessons`),
  answer: (orgId: string, lessonId: string, body: LessonAnswer) =>
    apiFetch<ApiLesson>(`/api/v1/orgs/${orgId}/lessons/${lessonId}/answer`, { method: "POST", body }),
  reword: (orgId: string, lessonId: string, text: string) =>
    apiFetch<ApiLesson>(`/api/v1/orgs/${orgId}/lessons/${lessonId}`, { method: "PATCH", body: { text } }),
  remove: (orgId: string, lessonId: string) => apiFetch<ApiLesson>(`/api/v1/orgs/${orgId}/lessons/${lessonId}`, { method: "DELETE" }),
};

/** Offers (ADR 0065): a bot asks whether to do by itself what you keep asking for. `routine`: as you changed it first. */
export const offerApi = {
  inChat: (orgId: string, threadId: string) => apiFetch<ApiOffer[]>(`/api/v1/orgs/${orgId}/offers?threadId=${threadId}`),
  answer: (orgId: string, offerId: string, body: { answer: "yes" | "no"; routine?: ApiRoutineInput }) =>
    apiFetch<ApiOffer>(`/api/v1/orgs/${orgId}/offers/${offerId}/answer`, { method: "POST", body }),
};

/** Routines: a bot repeats a task on a schedule, in its creator's DM. */
export const routineApi = {
  list: (orgId: string) => apiFetch<ApiRoutine[]>(`/api/v1/orgs/${orgId}/routines`),
  create: (orgId: string, routine: ApiRoutineInput) =>
    apiFetch<ApiRoutine>(`/api/v1/orgs/${orgId}/routines`, { method: "POST", body: routine }),
  /** Switch it on or off, or edit it: only the fields sent change. Its creator, owners and admins. */
  update: (orgId: string, routineId: string, patch: Partial<ApiRoutineInput>) =>
    apiFetch<ApiRoutine>(`/api/v1/orgs/${orgId}/routines/${routineId}`, { method: "PATCH", body: patch }),
  remove: (orgId: string, routineId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/routines/${routineId}`, { method: "DELETE" }),
  /** Run it once now, in its creator's DM. 409 while its last run is still going. */
  runNow: (orgId: string, routineId: string) =>
    apiFetch<{ runId: string; threadId: string }>(`/api/v1/orgs/${orgId}/routines/${routineId}/run-now`, { method: "POST" }),
};

/** Skills (ADR 0025): the organization's library, which bots have each skill, and skills.sh. */
export const skillApi = {
  list: (orgId: string) => apiFetch<ApiSkill[]>(`/api/v1/orgs/${orgId}/skills`),
  get: (orgId: string, skillId: string) => apiFetch<ApiSkillDetail>(`/api/v1/orgs/${orgId}/skills/${skillId}`),
  /** Owners and admins. */
  create: (orgId: string, input: { name: string; description: string; instructions: string }) =>
    apiFetch<ApiSkillDetail>(`/api/v1/orgs/${orgId}/skills`, { method: "POST", body: input }),
  /** What it says: owners and admins. Which bots have it (`botIds`, all of them): any member. */
  update: (orgId: string, skillId: string, change: { description?: string; instructions?: string; botIds?: string[] }) =>
    apiFetch<ApiSkillDetail>(`/api/v1/orgs/${orgId}/skills/${skillId}`, { method: "PATCH", body: change }),
  /** Owners and admins: out of the library and off every bot. */
  remove: (orgId: string, skillId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/skills/${skillId}`, { method: "DELETE" }),
  /** skills.sh's search (owners and admins). */
  search: (orgId: string, query: string) =>
    apiFetch<ApiFoundSkill[]>(`/api/v1/orgs/${orgId}/skills/search?q=${encodeURIComponent(query)}`),
  /** Every file of a skills.sh skill, before it's imported (owners and admins). */
  preview: (orgId: string, ref: string) =>
    apiFetch<ApiSkillPreview>(`/api/v1/orgs/${orgId}/skills/preview`, { method: "POST", body: { ref } }),
  /** Import it as previewed: 409 if it changed since, or the name is taken (owners and admins). */
  import: (orgId: string, ref: string, hash: string) =>
    apiFetch<ApiSkillDetail>(`/api/v1/orgs/${orgId}/skills/import`, { method: "POST", body: { ref, hash } }),
  /** Exactly these skills switched on for a bot (any member). */
  setOfBot: (orgId: string, botId: string, skillIds: string[]) =>
    apiFetch<string[]>(`/api/v1/orgs/${orgId}/bots/${botId}/skills`, { method: "PUT", body: { skillIds } }),
};

/** A bot's webhooks (ADR 0027). Owners and admins change them; the URL comes back only when made or renewed. */
export const webhookApi = {
  list: (orgId: string, botId: string) => apiFetch<ApiWebhook[]>(`/api/v1/orgs/${orgId}/bots/${botId}/webhooks`),
  create: (orgId: string, botId: string, body: { name: string; instructions: string }) =>
    apiFetch<ApiWebhook & { url: string }>(`/api/v1/orgs/${orgId}/bots/${botId}/webhooks`, { method: "POST", body }),
  update: (orgId: string, botId: string, webhookId: string, change: { name?: string; instructions?: string; enabled?: boolean }) =>
    apiFetch<ApiWebhook>(`/api/v1/orgs/${orgId}/bots/${botId}/webhooks/${webhookId}`, { method: "PATCH", body: change }),
  newUrl: (orgId: string, botId: string, webhookId: string) =>
    apiFetch<ApiWebhook & { url: string }>(`/api/v1/orgs/${orgId}/bots/${botId}/webhooks/${webhookId}/new-url`, { method: "POST" }),
  remove: (orgId: string, botId: string, webhookId: string) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/bots/${botId}/webhooks/${webhookId}`, { method: "DELETE" }),
};

/**
 * Your desktops (ADR 0033): computers linked in the desktop app to run your local agents. A desktop
 * is yours, not the organization's, so these routes aren't under an org. Anyone else's answers 404.
 */
export const desktopApi = {
  /** Newest first. */
  list: () => apiFetch<{ desktops: ApiDesktop[] }>("/api/v1/desktops"),
  /** Link a computer: the token is in this answer only, and goes straight to the desktop app. */
  create: (input: { name: string; platform: string; appVersion: string }) =>
    apiFetch<ApiNewDesktop>("/api/v1/desktops", { method: "POST", body: input }),
  /** A code that links one always-on computer, for 10 minutes. It ends the one made before it. */
  linkCode: () => apiFetch<ApiLinkCode>("/api/v1/desktops/link-code", { method: "POST" }),
  rename: (desktopId: string, name: string) => apiFetch<ApiDesktop>(`/api/v1/desktops/${desktopId}`, { method: "PATCH", body: { name } }),
  /** Unlink: its token stops working at once, and its open turns end. */
  remove: (desktopId: string) => apiFetch<void>(`/api/v1/desktops/${desktopId}`, { method: "DELETE" }),
};

/** "While you were away": the report on Home, and the same as a daily email. */
/** Notifications on your phones and browsers (ADR 0048). About you, not an organization. */
export const pushApi = {
  read: () => apiFetch<PushSettings>("/api/v1/push"),
  /** On for the device you're signed in on, until you sign out there. */
  switchOn: (address: PushAddress, name: string) =>
    apiFetch<PushSettings>("/api/v1/push/device", { method: "PUT", body: { ...address, name } }),
  switchOff: (deviceId: string) => apiFetch<void>(`/api/v1/push/devices/${deviceId}`, { method: "DELETE" }),
  setKinds: (kinds: Partial<PushKinds>) => apiFetch<PushSettings>("/api/v1/push/kinds", { method: "PATCH", body: kinds }),
  /** Send one to this device now. */
  test: () => apiFetch<void>("/api/v1/push/test", { method: "POST" }),
  /** Someone is using BotDesk here now, so phones stay quiet; or they just looked away. */
  looking: (looking: boolean) => apiFetch<void>("/api/v1/push/looking", { method: "POST", body: { looking }, keepalive: true }),
};

/** Slack (ADR 0063): the organization's app, and your own connection to it. */
export const slackApi = {
  team: (orgId: string) => apiFetch<SlackTeam>(`/api/v1/orgs/${orgId}/slack`),
  /** Checked with Slack first, which can take a few seconds. */
  saveKeys: (orgId: string, keys: SlackKeys) => apiFetch<SlackTeam>(`/api/v1/orgs/${orgId}/slack`, { method: "PUT", body: keys }),
  change: (orgId: string, approvals: boolean) => apiFetch<SlackTeam>(`/api/v1/orgs/${orgId}/slack`, { method: "PATCH", body: { approvals } }),
  remove: (orgId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/slack`, { method: "DELETE" }),
  mine: (orgId: string) => apiFetch<MySlack>(`/api/v1/orgs/${orgId}/slack/me`),
  newCode: (orgId: string) => apiFetch<{ message: string; expiresAt: string }>(`/api/v1/orgs/${orgId}/slack/me/code`, { method: "POST" }),
  changeMine: (orgId: string, change: { firstBotId?: string | null; mayApprove?: boolean }) =>
    apiFetch<MySlack>(`/api/v1/orgs/${orgId}/slack/me`, { method: "PATCH", body: change }),
  disconnect: (orgId: string) => apiFetch<void>(`/api/v1/orgs/${orgId}/slack/me`, { method: "DELETE" }),
};

export const undoApi = {
  /** Take back what a bot did (ADR 0051): the action ids of one receipt row, or of one line of the away report. */
  undo: (orgId: string, actionIds: string[]) => apiFetch<ApiUndoAnswer>(`/api/v1/orgs/${orgId}/actions/undo`, { method: "POST", body: { actionIds } }),
};

export const awayApi = {
  report: (orgId: string) => apiFetch<ApiAwayReport>(`/api/v1/orgs/${orgId}/away`),
  /** You saw the report made at `until`. `done`: put it away now, instead of keeping it for this visit. */
  seen: (orgId: string, until: string, done: boolean) =>
    apiFetch<void>(`/api/v1/orgs/${orgId}/away/seen`, { method: "POST", body: { until, done } }),
  email: (orgId: string) => apiFetch<ApiDailyEmail>(`/api/v1/orgs/${orgId}/away/email`),
  /** `minute` of the day in UTC; null switches it off. */
  setEmail: (orgId: string, minute: number | null) =>
    apiFetch<ApiDailyEmail>(`/api/v1/orgs/${orgId}/away/email`, { method: "PUT", body: { minute } }),
  /** Public: the link we sent to an address, to know it's yours. */
  confirmEmail: (token: string) => apiFetch<void>(`/api/v1/away/confirm/${encodeURIComponent(token)}`, { method: "POST" }),
  /** Public: the link in the email. */
  unsubscribe: (token: string) => apiFetch<void>(`/api/v1/away/unsubscribe/${encodeURIComponent(token)}`, { method: "POST" }),
};
