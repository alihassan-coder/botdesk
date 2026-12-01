import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

/** The secret URL, this once: copy it into the other app. */
export function WebhookUrlDialog({ shown, onClose }: { shown: { name: string; url: string } | null; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Dialog
      open={shown !== null}
      onOpenChange={(next) => {
        if (!next) {
          setCopied(false);
          onClose();
        }
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{shown?.name}: its URL</DialogTitle>
          <DialogDescription>Copy it now: it isn&apos;t shown again. Anyone with it can start tasks, so keep it secret, and make a new one if it leaks.</DialogDescription>
        </DialogHeader>
        <div className="flex items-center gap-2">
          <Input readOnly value={shown?.url ?? ""} aria-label="Webhook URL" className="font-mono text-xs" onFocus={(e) => e.target.select()} />
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label={copied ? "Copied" : "Copy URL"}
            onClick={() => {
              if (!shown) return;
              void navigator.clipboard.writeText(shown.url).then(() => setCopied(true), () => {});
            }}
          >
            {copied ? <Check /> : <Copy />}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          To try it: <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px] break-all">curl -X POST -H &quot;Content-Type: application/json&quot; -d &apos;{`{"test": true}`}&apos; {shown?.url}</code>
        </p>
        <DialogFooter>
          <Button onClick={() => { setCopied(false); onClose(); }}>Done</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
