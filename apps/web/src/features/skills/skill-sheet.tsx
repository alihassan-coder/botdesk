import { useEffect, useState } from "react";
import { Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useCurrentUser, useSkills } from "@/data/store";
import type { SkillDetail } from "@/data/types";
import { MarkdownText } from "@/features/messages/markdown";
import { EditSkill } from "./edit-skill";
import { RemoveSkill } from "./remove-skill";
import { SkillBots } from "./skill-bots";
import { SkillFiles } from "./skill-files";
import { SkillSource } from "./skill-source";

/** One skill, opened from the library: which bots have it (anyone switches), what it says, its files. */
export function SkillSheet({ skillId, onClose }: { skillId: string | null; onClose: () => void }) {
  return (
    <Sheet open={skillId !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-xl">
        {skillId && <SkillBody key={skillId} skillId={skillId} onRemoved={onClose} />}
      </SheetContent>
    </Sheet>
  );
}

function SkillBody({ skillId, onRemoved }: { skillId: string; onRemoved: () => void }) {
  const listed = useSkills().items.find((s) => s.id === skillId);
  const isAdmin = useCurrentUser().role !== "member";
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    let current = true;
    void actions.loadSkill(skillId).then((result) => {
      if (!current) return;
      if (result.ok) setDetail(result.skill);
      else setError(result.error);
    });
    return () => {
      current = false;
    };
  }, [skillId]);

  const skill = listed ?? detail;
  if (!skill) {
    return (
      <div className="flex flex-col gap-3 p-6">
        <SheetTitle className="sr-only">Skill</SheetTitle>
        {error ? <p className="text-sm text-muted-foreground">{error}</p> : <Skeleton className="h-40 rounded-xl" />}
      </div>
    );
  }

  return (
    <>
      <SheetHeader className="gap-2 border-b p-6 pr-12">
        <div className="flex flex-wrap items-center gap-2">
          <SheetTitle className="font-mono text-base">{skill.name}</SheetTitle>
          <SkillSource skill={skill} />
        </div>
        <SheetDescription className="text-pretty">{skill.description}</SheetDescription>
      </SheetHeader>
      <div className="flex flex-col gap-8 p-6">
        <SkillBots skillId={skill.id} botIds={skill.botIds} />
        <section className="flex flex-col gap-3" aria-labelledby="skill-instructions">
          <div className="flex items-center justify-between gap-2">
            <h3 id="skill-instructions" className="text-sm font-semibold">
              Instructions
            </h3>
            {isAdmin && detail && !editing && (
              <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
                <Pencil /> Edit
              </Button>
            )}
          </div>
          {!detail ? (
            error ? <p className="text-sm text-muted-foreground">{error}</p> : <Skeleton className="h-32 rounded-xl" />
          ) : editing ? (
            <EditSkill
              skill={detail}
              onDone={(saved) => {
                if (saved) setDetail(saved);
                setEditing(false);
              }}
            />
          ) : (
            <div className="rounded-xl border bg-muted/30 p-4 text-sm">
              {detail.instructions ? <MarkdownText text={detail.instructions} /> : <p className="text-muted-foreground">No instructions.</p>}
            </div>
          )}
        </section>
        <section className="flex flex-col gap-2" aria-labelledby="skill-files">
          <h3 id="skill-files" className="text-sm font-semibold">
            Files
          </h3>
          <SkillFiles files={skill.files} texts={detail?.otherFiles} />
          <p className="text-xs text-muted-foreground">
            A bot reads SKILL.md when a task matches, and the other files when the instructions point to them. Open a file to read it.
            Scripts are kept as text and never run.
          </p>
        </section>
        {isAdmin && <RemoveSkill skillId={skill.id} name={skill.name} onRemoved={onRemoved} />}
      </div>
    </>
  );
}
