import { useEffect } from "react";
import Link from "next/link";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { budgetUse } from "@/lib/budget";
import { describeBotComputer } from "@/lib/computer";
import { formatUsd } from "@/lib/format";
import { looserThan } from "@/lib/security-level";
import { actions, useBotRoutines, useCurrentUser, useModel, useOrg } from "@/data/store";
import { useOrgDefaultLabel } from "@/features/bots/org-default";
import type { Bot, SecurityLevel } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { BotTools } from "@/features/bots/bot-tools";
import { BotSkills } from "@/features/skills/bot-skills";
import { EditBotDialog } from "@/features/bots/edit-bot-dialog";
import { BotBrowser } from "@/features/browser/bot-browser";
import { BotCloudComputer } from "@/features/computer/bot-cloud-computer";
import { BotFiles } from "@/features/files/bot-files";
import { FollowUpCard } from "@/features/follow-ups/follow-up-card";
import { useFreshFollowUps } from "@/features/follow-ups/waiting-follow-ups";
import { BotLessons } from "@/features/lessons/bot-lessons";
import { BotWaits } from "@/features/local-turns/bot-waits";
import { BotMemories } from "@/features/memory/bot-memories";
import { RemoveBotButton } from "@/features/bots/remove-bot-button";
import { BotTrust } from "@/features/approvals/bot-trust";
import { canChangeRoutine, toggle } from "@/features/routines/routine-card";
import { barColor } from "@/features/settings/budget-list";
import { securityLabel } from "@/features/bots/security-levels";

/** The details pane for a DM: who this bot is, its tools, skills, routines, what it remembers, its files. */
export function BotDetails({ bot }: { bot: Bot }) {
  return (
    <Tabs defaultValue="details" className="flex h-full flex-col gap-0">
      {/* Six tabs in a narrow pane: small type so all of them fit, each as wide as its name (never squeezed
          under it), and a pane narrower still scrolls them sideways. */}
      <TabsList className="mx-3 mt-3 flex w-auto shrink-0 justify-start overflow-x-auto scroll-fade-x scrollbar-none *:px-1 *:text-xs">
        <TabsTrigger value="details">Details</TabsTrigger>
        <TabsTrigger value="tools">Tools</TabsTrigger>
        <TabsTrigger value="skills">Skills</TabsTrigger>
        <TabsTrigger value="routines">Routines</TabsTrigger>
        <TabsTrigger value="memory">Memory</TabsTrigger>
        <TabsTrigger value="computer">Computer</TabsTrigger>
      </TabsList>
      <div className="flex-1 overflow-y-auto p-4">
        <TabsContent value="details"><Profile bot={bot} /></TabsContent>
        <TabsContent value="tools"><BotTools bot={bot} /></TabsContent>
        <TabsContent value="skills"><BotSkills bot={bot} /></TabsContent>
        <TabsContent value="routines"><Routines botId={bot.id} /><FollowUps botId={bot.id} /></TabsContent>
        <TabsContent value="memory"><BotMemories bot={bot} compact /></TabsContent>
        <TabsContent value="computer"><Computer bot={bot} /></TabsContent>
      </div>
    </Tabs>
  );
}

function Profile({ bot }: { bot: Bot }) {
  const model = useModel(bot.modelId);
  const orgDefault = useOrgDefaultLabel();
  // Any member can edit a bot; removing one takes an owner or admin.
  const canRemove = useCurrentUser().role !== "member";

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col items-start gap-3">
        <BotAvatar name={bot.name} color={bot.avatarColor} size="lg" status={bot.status} />
        <div>
          <h2 className="text-lg font-semibold tracking-tight">{bot.name}</h2>
          <p className="text-sm text-muted-foreground">{bot.role} · @{bot.handle}</p>
        </div>
        <BotWaits bot={bot} />
        {bot.description && <p className="text-sm leading-relaxed">{bot.description}</p>}
        <div className="flex gap-2">
          <EditBotDialog bot={bot} />
          {canRemove && <RemoveBotButton bot={bot} />}
        </div>
      </div>
      <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-2.5 text-sm">
        <dt className="text-muted-foreground">Model</dt>
        <dd>{model?.name ?? (bot.modelId || orgDefault)}</dd>
        <dt className="text-muted-foreground">Security level</dt>
        <dd><BotLevel level={bot.securityLevel} /></dd>
        <dt className="text-muted-foreground">Computer</dt>
        <dd>{describeBotComputer(bot.computer)}</dd>
      </dl>
      <BudgetThisMonth bot={bot} />
      <BotTrust bot={bot} />
      <BotLessons bot={bot} />
    </div>
  );
}

/** Spend this month against the bot's budget (0 = no limit), fresh each time the pane opens. */
function BudgetThisMonth({ bot }: { bot: Bot }) {
  useEffect(() => {
    void actions.loadUsage();
  }, [bot.id]);
  const use = budgetUse(bot.spentThisMonthUsd, bot.monthlyBudgetUsd);

  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="flex justify-between gap-2">
        <span className="text-muted-foreground">Budget this month</span>
        <span className="tabular-nums">
          {use.level === "none" ? `${formatUsd(bot.spentThisMonthUsd)} · no limit` : `${formatUsd(bot.spentThisMonthUsd)} of ${formatUsd(bot.monthlyBudgetUsd)}`}
        </span>
      </div>
      {use.level !== "none" && <Progress value={use.percent} className={barColor(use.level)} aria-label="Budget used" />}
      {use.level === "near" && <p className="text-xs text-muted-foreground">Close to its budget. Raise it with Edit if it needs more this month.</p>}
      {use.level === "reached" && (
        <p className="text-xs text-destructive">Reached its budget: it won&apos;t reply until you raise it with Edit or the month ends.</p>
      )}
    </div>
  );
}

function Routines({ botId }: { botId: string }) {
  const routines = useBotRoutines(botId);
  const me = useCurrentUser();
  if (routines.length === 0) {
    return <Empty text="No routines yet. Create one on the Routines page and this bot runs it on schedule, in your chat." />;
  }

  return (
    <ul className="flex flex-col gap-2">
      {routines.map((r) => (
        <li key={r.id} className="flex items-start gap-3 rounded-xl border p-3">
          <div className="min-w-0 flex-1">
            <Link href="/routines" className="text-sm font-medium hover:underline">{r.name}</Link>
            <p className="text-xs text-muted-foreground">{r.schedule}{r.timezone ? ` (${r.timezone})` : ""}</p>
          </div>
          <Switch checked={r.enabled} disabled={!canChangeRoutine(r, me)} onCheckedChange={() => void toggle(r)} aria-label={`Run ${r.name}`} />
        </li>
      ))}
    </ul>
  );
}

/** When it comes back by itself (ADR 0054), below what it repeats. */
function FollowUps({ botId }: { botId: string }) {
  const followUps = useFreshFollowUps(botId);
  if (followUps.length === 0) return null;
  return (
    <section aria-labelledby="bot-follow-ups" className="mt-6 flex flex-col gap-2">
      <h3 id="bot-follow-ups" className="text-sm font-medium">Follow-ups</h3>
      {followUps.map((followUp) => <FollowUpCard key={followUp.id} followUp={followUp} />)}
    </section>
  );
}

/** What the bot has besides apps: its Files, and its Browser (ADR 0017) or its own cloud computer (ADR 0020). */
function Computer({ bot }: { bot: Bot }) {
  return (
    <div className="flex flex-col gap-6">
      <BotFiles bot={bot} />
      {bot.computer === "cloud" ? <BotCloudComputer bot={bot} /> : <BotBrowser bot={bot} />}
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="py-6 text-center text-sm text-muted-foreground">{text}</p>;
}

/** The bot's own level, and the organization's ceiling when that's lower (it's what applies). */
function BotLevel({ level }: { level: SecurityLevel }) {
  const ceiling = useOrg().maxSecurityLevel;
  if (!looserThan(level, ceiling)) {
    if (level !== "full-access") return securityLabel(level);
    // A warning, not a plain label: this bot acts without asking anyone (ADR 0030 §7).
    return <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-xs font-medium text-destructive">Full access · never asks</span>;
  }
  return (
    <>
      {securityLabel(level)}
      <span className="block text-xs text-muted-foreground">Capped at {securityLabel(ceiling)} by the organization</span>
    </>
  );
}
