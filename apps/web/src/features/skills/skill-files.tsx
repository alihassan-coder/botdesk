import { ChevronRight, FileText } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { SkillFile, SkillFileText } from "@/data/types";
import { formatBytes } from "@/lib/format";

/**
 * A skill's files. SKILL.md's instructions are shown above this list; every other file opens here to
 * its full text, so whoever adds or checks a skill reads everything a bot can read.
 */
export function SkillFiles({ files, texts }: { files: SkillFile[]; texts?: SkillFileText[] }) {
  return (
    <ul className="divide-y rounded-xl border text-sm">
      {files.map((file) => {
        const text = texts?.find((t) => t.path === file.path);
        const row = (
          <>
            <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <span className="min-w-0 flex-1 truncate font-mono text-xs">{file.path}</span>
            <span className="text-xs text-muted-foreground tabular-nums">{formatBytes(file.sizeBytes)}</span>
          </>
        );
        if (!text) {
          return (
            <li key={file.path} className="flex items-center gap-2 px-3 py-2">
              {row}
            </li>
          );
        }
        return (
          <li key={file.path}>
            <Collapsible>
              <CollapsibleTrigger className="group flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-accent/40 focus-visible:bg-accent/40 focus-visible:outline-none">
                <ChevronRight className="size-3.5 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-90" aria-hidden />
                {row}
              </CollapsibleTrigger>
              <CollapsibleContent>
                <pre className="mx-3 mb-3 max-h-80 overflow-auto rounded-lg bg-muted/50 p-3 font-mono text-xs whitespace-pre-wrap break-words">
                  {text.contents || "(empty)"}
                </pre>
              </CollapsibleContent>
            </Collapsible>
          </li>
        );
      })}
    </ul>
  );
}
