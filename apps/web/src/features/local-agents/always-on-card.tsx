import { useState } from "react";
import { PcCase } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { actions, type NewLinkCode } from "@/data/store";
import { AddAlwaysOn } from "./add-always-on";
import { ComputerLinked } from "./computer-linked";
import { useNewComputer } from "./use-new-computer";

/**
 * "Add a computer that's always on" (ADR 0052): bots work on a computer of yours while your laptop is
 * closed. Opening it makes a link code; the dialog shows the one command to run there, and the computer
 * as soon as it's linked.
 */
export function AlwaysOnCard() {
  const [open, setOpen] = useState(false);
  /** The code in the dialog, or why there's none; null while it's being made. */
  const [link, setLink] = useState<NewLinkCode | null>(null);
  const computer = useNewComputer(open && link?.ok && !link.sample ? link.before : null);

  const newCode = () => {
    setLink(null);
    void actions.newLinkCode().then(setLink);
  };

  return (
    <div className="flex flex-wrap items-center gap-4 rounded-2xl border p-4">
      <span className="grid size-9 shrink-0 place-items-center rounded-[10px] bg-brand/10 text-brand">
        <PcCase className="size-4.5" aria-hidden />
      </span>
      <p className="min-w-0 flex-1 basis-64 text-sm text-pretty">
        Have a mini PC, a home server or an old laptop that&apos;s always on? Your bots can work there day and night, also while your laptop
        is closed.
      </p>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (next) newCode();
        }}
      >
        <DialogTrigger asChild>
          <Button variant="outline">Add a computer that&apos;s always on</Button>
        </DialogTrigger>
        <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-lg">
          {computer ? <ComputerLinked desktop={computer} onDone={() => setOpen(false)} /> : <AddAlwaysOn link={link} onNewCode={newCode} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}
