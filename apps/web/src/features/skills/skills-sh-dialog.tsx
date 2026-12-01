import { useState } from "react";
import { Download, Search } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { actions } from "@/data/store";
import type { FoundSkill } from "@/data/types";
import { formatCount } from "@/lib/format";
import { SkillsShPreview } from "./skills-sh-preview";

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

  if (picked) return <SkillsShPreview key={picked.ref} found={picked} onBack={() => setPicked(null)} onImported={onImported} />;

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
