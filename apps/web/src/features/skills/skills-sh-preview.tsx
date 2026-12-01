import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { actions } from "@/data/store";
import type { FoundSkill, SkillPreview } from "@/data/types";
import { MarkdownText } from "@/features/messages/markdown";
import { SkillFiles } from "./skill-files";

type Loaded = { status: "loading" } | { status: "ready"; preview: SkillPreview } | { status: "error"; error: string };

/** Every file of one skills.sh skill, then Import. */
export function SkillsShPreview({ found, onBack, onImported }: { found: FoundSkill; onBack: () => void; onImported: (skillId: string) => void }) {
  const [loaded, setLoaded] = useState<Loaded>({ status: "loading" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    void actions.previewSkillsSh(found.ref).then((result) => {
      if (current) setLoaded(result.ok ? { status: "ready", preview: result.preview } : { status: "error", error: result.error });
    });
    return () => {
      current = false;
    };
  }, [found.ref]);

  async function importIt(preview: SkillPreview) {
    setBusy(true);
    setError("");
    const result = await actions.importSkillsSh(preview.ref, preview.hash);
    setBusy(false);
    if (result.ok) {
      toast.success(`Imported ${preview.name}. Switch it on for the bots that need it.`);
      onImported(result.skillId);
    } else setError(result.error);
  }

  return (
    <>
      <DialogHeader className="gap-1.5 border-b p-6">
        <Button variant="ghost" size="sm" className="-ml-2 self-start" onClick={onBack}>
          <ArrowLeft /> Results
        </Button>
        <DialogTitle className="font-mono">{found.name}</DialogTitle>
        <DialogDescription className="flex flex-wrap items-center gap-x-2">
          <span>{found.source}</span>
          <a
            href={`https://skills.sh/${found.ref}`}
            target="_blank"
            rel="noreferrer noopener"
            className="inline-flex items-center gap-1 underline-offset-2 hover:underline"
          >
            On skills.sh <ExternalLink className="size-3" aria-hidden />
          </a>
        </DialogDescription>
      </DialogHeader>
      <div className="flex-1 overflow-y-auto p-6">
        {loaded.status === "loading" && (
          <div className="flex flex-col gap-3" role="status">
            <span className="sr-only">Loading the skill…</span>
            <Skeleton className="h-6 w-2/3" />
            <Skeleton className="h-40 rounded-xl" />
          </div>
        )}
        {loaded.status === "error" && (
          <Alert variant="destructive">
            <AlertDescription>{loaded.error}</AlertDescription>
          </Alert>
        )}
        {loaded.status === "ready" && (
          <div className="flex flex-col gap-5">
            {loaded.preview.description && <p className="text-sm text-pretty">{loaded.preview.description}</p>}
            <section aria-labelledby="preview-files" className="flex flex-col gap-2">
              <h3 id="preview-files" className="text-sm font-semibold">
                Files
              </h3>
              <SkillFiles files={loaded.preview.files} texts={loaded.preview.otherFiles} />
              {loaded.preview.otherFiles.length > 0 && (
                <p className="text-xs text-muted-foreground">Open each file to read it: a bot with this skill reads them too.</p>
              )}
            </section>
            <section aria-labelledby="preview-instructions" className="flex flex-col gap-2">
              <h3 id="preview-instructions" className="text-sm font-semibold">
                Instructions
              </h3>
              <div className="rounded-xl border bg-muted/30 p-4 text-sm">
                <MarkdownText text={loaded.preview.instructions || "No instructions."} />
              </div>
            </section>
          </div>
        )}
      </div>
      <DialogFooter className="flex-col items-stretch gap-2 border-t p-4 sm:flex-row sm:items-center">
        {loaded.status === "ready" && loaded.preview.taken ? (
          <p className="text-sm text-muted-foreground sm:mr-auto">Your library already has a skill called {loaded.preview.name}.</p>
        ) : (
          <p className="text-xs text-muted-foreground sm:mr-auto">Scripts in a skill are kept as text and never run.</p>
        )}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <Button
          disabled={loaded.status !== "ready" || loaded.preview.taken || busy}
          onClick={() => loaded.status === "ready" && void importIt(loaded.preview)}
        >
          {busy ? "Importing…" : "Import skill"}
        </Button>
      </DialogFooter>
    </>
  );
}
