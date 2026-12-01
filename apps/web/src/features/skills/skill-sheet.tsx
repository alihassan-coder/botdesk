import { useEffect, useState } from "react";
import { Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { actions, useBots, useCurrentUser, useSkills } from "@/data/store";
import type { SkillDetail } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { MarkdownText } from "@/features/messages/markdown";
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

/** Which bots have this skill: anyone may switch it on or off for any bot, as with a bot's Tools. */
function SkillBots({ skillId, botIds }: { skillId: string; botIds: string[] }) {
  const bots = useBots();
  return (
    <section className="flex flex-col gap-2" aria-labelledby="skill-bots">
      <h3 id="skill-bots" className="text-sm font-semibold">
        Bots with this skill
      </h3>
      {bots.length === 0 ? (
        <p className="text-sm text-muted-foreground">No bots yet.</p>
      ) : (
        <ul className="divide-y rounded-xl border">
          {bots.map((bot) => {
            const on = botIds.includes(bot.id);
            const label = `${on ? "Switch off" : "Switch on"} for ${bot.name}`;
            return (
              <li key={bot.id} className="flex items-center gap-3 px-3 py-2.5">
                <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{bot.name}</p>
                  {bot.role && <p className="truncate text-xs text-muted-foreground">{bot.role}</p>}
                </div>
                <Switch
                  checked={on}
                  aria-label={label}
                  onCheckedChange={async (next) => {
                    const result = await actions.setBotSkill(bot.id, skillId, next);
                    if (!result.ok) toast.error(result.error);
                  }}
                />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** Owners and admins: change when to use it and what it says (its other files stay). */
function EditSkill({ skill, onDone }: { skill: SkillDetail; onDone: (saved: SkillDetail | null) => void }) {
  const [description, setDescription] = useState(skill.description);
  const [instructions, setInstructions] = useState(skill.instructions);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const unchanged = description.trim() === skill.description && instructions.trim() === skill.instructions.trim();

  async function save() {
    setBusy(true);
    setError("");
    const result = await actions.updateSkill(skill.id, { description: description.trim(), instructions: instructions.trim() });
    setBusy(false);
    if (result.ok) onDone(result.skill);
    else setError(result.error);
  }

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Field>
        <FieldLabel htmlFor="skill-edit-description">When to use it</FieldLabel>
        <Textarea id="skill-edit-description" value={description} onChange={(e) => setDescription(e.target.value)} rows={3} maxLength={1024} />
      </Field>
      <Field>
        <FieldLabel htmlFor="skill-edit-instructions">Instructions</FieldLabel>
        <Textarea
          id="skill-edit-instructions"
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          rows={14}
          maxLength={100_000}
          className="font-mono text-xs"
        />
        <FieldDescription>Markdown. Bots with this skill read the new text from their next message.</FieldDescription>
      </Field>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={() => onDone(null)} disabled={busy}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy || unchanged || !description.trim() || !instructions.trim()}>
          {busy ? "Saving…" : "Save"}
        </Button>
      </div>
    </form>
  );
}

function RemoveSkill({ skillId, name, onRemoved }: { skillId: string; name: string; onRemoved: () => void }) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="ghost" className="self-start text-destructive hover:text-destructive">
          <Trash2 /> Remove from library
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove {name}?</AlertDialogTitle>
          <AlertDialogDescription>It goes from your library and from every bot that has it. This can&apos;t be undone.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            onClick={async () => {
              const result = await actions.removeSkill(skillId);
              if (result.ok) {
                toast.success(`Removed ${name}`);
                onRemoved();
              } else toast.error(result.error);
            }}
          >
            Remove
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
