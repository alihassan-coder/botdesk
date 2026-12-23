"use client";

import { useEffect, useState } from "react";
import { BookOpen, Plus, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useAuthStatus, useCurrentUser, useOrg, useSkills } from "@/data/store";
import { PageHeader } from "@/features/shell/page-header";
import { NewSkillDialog } from "./new-skill-dialog";
import { SkillCard } from "./skill-card";
import { SkillSheet } from "./skill-sheet";
import { SkillsShDialog } from "./skills-sh-dialog";

/**
 * /skills: the organization's Skills library (ADR 0025). Know-how written once and given to any bots.
 * Everyone sees it and switches skills on for bots; owners and admins write skills and import them
 * from skills.sh.
 */
export function SkillsScreen() {
  const library = useSkills();
  const isAdmin = useCurrentUser().role !== "member";
  const [writing, setWriting] = useState(false);
  const [finding, setFinding] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);

  const signedIn = useAuthStatus() === "signed-in";
  const orgId = useOrg().id;

  useEffect(() => {
    if (signedIn) void actions.loadSkills(); // on a reload the page is here before the session is (`AuthGate`)
  }, [signedIn, orgId]);

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Skills">
        {isAdmin && (
          <>
            <Button variant="outline" size="sm" onClick={() => setFinding(true)}>
              <Search /> Find on skills.sh
            </Button>
            <Button size="sm" onClick={() => setWriting(true)}>
              <Plus /> New skill
            </Button>
          </>
        )}
      </PageHeader>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-3xl flex-col gap-6 p-4 md:p-8">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Skills</h2>
            <p className="mt-1 max-w-prose text-sm text-pretty text-muted-foreground">
              Your team&apos;s know-how, written once and given to any bot. A bot sees each skill&apos;s name and when to use
              it, and reads the whole skill when a task needs it.
            </p>
          </div>
          {library.status === "loading" && library.items.length === 0 ? (
            <div className="flex flex-col gap-3" role="status">
              <span className="sr-only">Loading skills…</span>
              <Skeleton className="h-28 rounded-2xl" />
              <Skeleton className="h-28 rounded-2xl" />
            </div>
          ) : library.status === "error" && library.items.length === 0 ? (
            <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed p-6 text-sm text-muted-foreground">
              <p>Couldn&apos;t load your skills.</p>
              <Button variant="outline" size="sm" onClick={() => void actions.loadSkills()}>
                Try again
              </Button>
            </div>
          ) : library.items.length === 0 ? (
            <Empty className="rounded-2xl border border-dashed">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <BookOpen />
                </EmptyMedia>
                <EmptyTitle>No skills yet</EmptyTitle>
                <EmptyDescription>
                  {isAdmin
                    ? "Write one, like how your team answers customers, or find one on skills.sh. Then switch it on for the bots that need it."
                    : "Owners and admins add skills. Once there are some, you can switch them on for any bot."}
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <ul className="flex flex-col gap-3">
              {library.items.map((skill) => (
                <li key={skill.id}>
                  <SkillCard skill={skill} onOpen={() => setOpenId(skill.id)} />
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <SkillSheet skillId={openId} onClose={() => setOpenId(null)} />
      <NewSkillDialog open={writing} onClose={() => setWriting(false)} onCreated={setOpenId} />
      <SkillsShDialog open={finding} onClose={() => setFinding(false)} onImported={setOpenId} />
    </div>
  );
}
