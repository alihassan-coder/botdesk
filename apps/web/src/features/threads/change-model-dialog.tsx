import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { actions } from "@/data/store";
import type { Bot, Message } from "@/data/types";
import { ModelPicker } from "@/features/bots/model-picker";

/** Another model for this bot, right where the old one failed: pick it, and the same message is answered with it. */
export function ChangeModelDialog({ bot, message, variant }: { bot: Bot; message: Message; variant: "default" | "ghost" }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant={variant}>Change model</Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Change {bot.name}&apos;s model</DialogTitle>
          <DialogDescription>{bot.name} answers your message again with it, and uses it from now on.</DialogDescription>
        </DialogHeader>
        {/* Mounted only while open, so it starts from the bot's current model each time. */}
        <ChangeModelForm bot={bot} message={message} onDone={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ChangeModelForm({ bot, message, onDone }: { bot: Bot; message: Message; onDone: () => void }) {
  const [modelId, setModelId] = useState(bot.modelId);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function save() {
    setSaving(true);
    setError("");
    const saved = await actions.editBot(bot.id, { modelId });
    const result = saved.ok ? await actions.tryAgain(message) : saved;
    setSaving(false);
    if (!result.ok) return setError(result.error);
    onDone();
  }

  return (
    <>
      <Field>
        <FieldLabel htmlFor="change-model">Model</FieldLabel>
        <ModelPicker id="change-model" value={modelId} onChange={setModelId} />
      </Field>
      {error && <p role="alert" className="text-sm text-pretty text-destructive">{error}</p>}
      <DialogFooter>
        <Button variant="ghost" onClick={onDone}>Cancel</Button>
        <Button disabled={saving || modelId === bot.modelId} onClick={() => void save()}>{saving ? "Changing…" : "Change and try again"}</Button>
      </DialogFooter>
    </>
  );
}
