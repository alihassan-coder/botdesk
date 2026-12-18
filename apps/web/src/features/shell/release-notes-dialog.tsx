import { ExternalLink } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import type { AppUpdate } from "@/data/types";

/**
 * "What's new" in a new version of the desktop app: its release notes (plain text from the app),
 * then a link to the release on GitHub.
 */
export function ReleaseNotesDialog({ update, children }: { update: AppUpdate; children: React.ReactNode }) {
  return (
    <Dialog>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>What&apos;s new in BotDesk {update.version}</DialogTitle>
          <DialogDescription>You have {update.currentVersion}. The new version installs when the app restarts.</DialogDescription>
        </DialogHeader>
        <div className="max-h-[50dvh] overflow-y-auto overscroll-contain rounded-xl bg-muted/50 p-4 text-sm leading-relaxed whitespace-pre-wrap">
          {update.releaseNotes?.trim() || "No notes came with this version."}
        </div>
        {update.releaseUrl && (
          <DialogFooter className="sm:justify-start">
            <Button variant="link" className="h-auto px-0" asChild>
              <a href={update.releaseUrl} target="_blank" rel="noreferrer">
                The release on GitHub <ExternalLink aria-hidden />
              </a>
            </Button>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}
