import { useEffect, useState } from "react";
import { ArrowLeft, Download, ExternalLink, Search } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { actions } from "@/data/store";
import type { FoundSkill, SkillPreview } from "@/data/types";
import { MarkdownText } from "@/features/messages/markdown";
import { formatCount } from "@/lib/format";
import { SkillFiles } from "./skill-files";

/**
 * Owners and admins: find a skill on skills.sh, read every file of it, then import it into the library.
 * What's imported is what was read here: BotDesk downloads it again and refuses it if it changed.
 */
export function SkillsShDialog({ open, onClose, onImported }: { open: boolean; onClose: () => void; onImported: (skillId: string) => void }) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="flex max-h-[90svh] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl">
        {open && (
          <FindSkill
            onImported={(skillId) => {
              onClose();
              onImported(skillId);
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

type Results = { status: "idle" } | { status: "searching"; query: string } | { status: "done"; query: string; items: FoundSkill[] } | { status: "error"; error: string };

function FindSkill({ onImported }: { onImported: (skillId: string) => void }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Results>({ status: "idle" });
  const [picked, setPicked] = useState<FoundSkill | null>(null);

  async function search() {
    const q = query.trim();
    if (!q) return;
    setResults({ status: "searching", query: q });
    const found = await actions.searchSkillsSh(q);
    setResults(found.ok ? { status: "done", query: q, items: found.items } : { status: "error", error: found.error });
  }

  if (picked) return <Preview key={picked.ref} found={picked} onBack={() => setPicked(null)} onImported={onImported} />;

  return (
    <>
      <DialogHeader className="gap-1.5 border-b p-6">
        <DialogTitle>Find a skill on skills.sh</DialogTitle>
        <DialogDescription>
          Skills shared by the community. Read one before you import it: it becomes your team&apos;s own copy, and bots with it follow what it says.
        </DialogDescription>
        <form
          role="search"
          className="mt-3 flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void search();
          }}
        >
          <Input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Try “copywriting”, “code review” or “seo”"
            aria-label="Search skills.sh"
            maxLength={100}
            autoFocus
          />
          <Button type="submit" disabled={!query.trim() || results.status === "searching"}>
            <Search /> Search
          </Button>
        </form>
      </DialogHeader>
      <div className="min-h-48 flex-1 overflow-y-auto p-2" aria-live="polite">
        {results.status === "idle" && <p className="p-4 text-sm text-muted-foreground">Search by what the skill should help with.</p>}
        {results.status === "searching" && (
          <div className="flex flex-col gap-2 p-2" role="status">
            <span className="sr-only">Searching skills.sh…</span>
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-14 rounded-lg" />
            ))}
          </div>
        )}
        {results.status === "error" && (
          <Alert variant="destructive" className="m-2 w-auto">
            <AlertDescription>{results.error}</AlertDescription>
          </Alert>
        )}
        {results.status === "done" &&
          (results.items.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">No skills match “{results.query}”. Try other words.</p>
          ) : (
            <ul className="flex flex-col">
              {results.items.map((item) => (
                <li key={item.ref}>
                  <button
                    type="button"
                    onClick={() => setPicked(item)}
                    className="flex w-full items-center gap-3 rounded-lg px-4 py-3 text-left transition-colors hover:bg-accent focus-visible:bg-accent focus-visible:outline-none"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-mono text-sm font-medium">{item.name}</p>
                      <p className="truncate text-xs text-muted-foreground">{item.source}</p>
                    </div>
                    {item.installs > 0 && (
                      <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                        <Download className="mr-1 inline size-3" aria-hidden />
                        {formatCount(item.installs)}
                        <span className="sr-only"> installs</span>
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          ))}
      </div>
    </>
  );
}

type Loaded = { status: "loading" } | { status: "ready"; preview: SkillPreview } | { status: "error"; error: string };

/** Every file of one skills.sh skill, then Import. */
function Preview({ found, onBack, onImported }: { found: FoundSkill; onBack: () => void; onImported: (skillId: string) => void }) {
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
