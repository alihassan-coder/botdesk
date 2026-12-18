import { useState, useTransition } from "react";
import { Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { actions } from "@/data/store";
import type { Desktop } from "@/data/types";

/** A pencil next to a computer's name: the name chats show ("Working in Claude Code on Ali's PC"). */
export function RenameDesktopDialog({ desktop }: { desktop: Desktop }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon-sm" className="tap-target" aria-label={`Rename ${desktop.name}`} title="Rename">
          <Pencil />
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-sm">
        {/* Remounted on every open, so it starts from the current name. */}
        {open && <RenameForm desktop={desktop} onDone={() => setOpen(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function RenameForm({ desktop, onDone }: { desktop: Desktop; onDone: () => void }) {
  const [name, setName] = useState(desktop.name);
  const [error, setError] = useState<string | null>(null);
  const [saving, startSaving] = useTransition();

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() === desktop.name) return onDone();
        startSaving(async () => {
          const result = await actions.renameDesktop(desktop.id, name);
          if (!result.ok) return setError(result.error);
          onDone();
        });
      }}
    >
      <DialogHeader>
        <DialogTitle>Rename computer</DialogTitle>
        <DialogDescription>Chats show this name while your bots work on it.</DialogDescription>
      </DialogHeader>
      <Field data-invalid={error ? true : undefined}>
        <FieldLabel htmlFor="desktop-name">Name</FieldLabel>
        <Input
          id="desktop-name"
          value={name}
          maxLength={60}
          autoFocus
          autoComplete="off"
          aria-invalid={error ? true : undefined}
          onChange={(e) => {
            setName(e.target.value);
            setError(null);
          }}
        />
        {error && <FieldError>{error}</FieldError>}
      </Field>
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={saving || name.trim() === ""}>{saving ? "Saving…" : "Save"}</Button>
      </DialogFooter>
    </form>
  );
}
