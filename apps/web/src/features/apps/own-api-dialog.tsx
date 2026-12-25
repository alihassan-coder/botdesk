import { useState } from "react";
import { CircleCheck, CircleX, TriangleAlert } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { actions, useBots } from "@/data/store";
import type { OwnApi, OwnApiTest } from "@/data/types";
import { askedOf, docsLine, formOf, inputOf, isMissing, keepsKey, KEY_KINDS, losesBots, type OwnApiForm } from "@/lib/own-api";
import { OwnApiAccess } from "./bot-access";

/**
 * Owners and admins: connect any app by the address of its API and a key (ADR 0060), or change one (`api`).
 * It can be asked once before saving. A new one leads to which bots may use it; the key is never shown again.
 */
export function OwnApiDialog({ open, api = null, onClose }: { open: boolean; api?: OwnApi | null; onClose: () => void }) {
  const [added, setAdded] = useState<OwnApi | null>(null);
  const close = () => {
    setAdded(null);
    onClose();
  };
  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-lg">
        {open && (added ? <Connected api={added} onDone={close} /> : <OwnApiFormFields key={api?.id ?? "new"} saved={api} onAdded={setAdded} onClose={close} />)}
      </DialogContent>
    </Dialog>
  );
}

/** Step 2: it's saved; which bots get it, and what they know about it. */
function Connected({ api, onDone }: { api: OwnApi; onDone: () => void }) {
  const hasBots = useBots().length > 0;
  return (
    <>
      <DialogHeader>
        <DialogTitle>{api.name} is connected</DialogTitle>
        <DialogDescription>
          {docsLine(api)}.{api.docsKind === "none" && " Without it, bots have to guess its addresses. Add a link to it, or a few words about it, with Edit."}
        </DialogDescription>
      </DialogHeader>
      {hasBots ? <OwnApiAccess api={api} onDone={onDone} /> : (
        <DialogFooter><Button type="button" onClick={onDone}>Done</Button></DialogFooter>
      )}
    </>
  );
}

function OwnApiFormFields({ saved, onAdded, onClose }: { saved: OwnApi | null; onAdded: (api: OwnApi) => void; onClose: () => void }) {
  const [form, setForm] = useState(() => formOf(saved));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (change: Partial<OwnApiForm>) => setForm((f) => ({ ...f, ...change }));
  const kind = KEY_KINDS.find((k) => k.value === form.keyKind) ?? KEY_KINDS[0];

  async function submit() {
    setSaving(true);
    setError("");
    const result = await actions.saveOwnApi(inputOf(form), saved?.id);
    if (!result.ok) {
      setSaving(false);
      return setError(result.error);
    }
    if (saved) return onClose();
    await actions.loadToolsOfBots();
    onAdded(result.api);
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      className="flex flex-col gap-5"
    >
      <DialogHeader>
        <DialogTitle>{saved ? `Edit ${saved.name}` : "Connect any API"}</DialogTitle>
        <DialogDescription>
          For an app that isn&apos;t in the list: your shop, your booking system, your own software. Its settings or its documentation give you the address and the key.
        </DialogDescription>
      </DialogHeader>

      <Field>
        <FieldLabel htmlFor="own-api-name">Name</FieldLabel>
        <Input id="own-api-name" value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="Acme shop" maxLength={80} autoComplete="off" required />
      </Field>
      <Field>
        <FieldLabel htmlFor="own-api-address">Address of its API</FieldLabel>
        <Input id="own-api-address" type="url" inputMode="url" value={form.address} onChange={(e) => set({ address: e.target.value })} placeholder="https://api.example.com/v1" autoComplete="off" required />
        <FieldDescription>Bots only reach what is under this address. Everyone here can see it, so a key in it isn&apos;t kept secret.</FieldDescription>
      </Field>

      <Field>
        <FieldLabel htmlFor="own-api-kind">How it takes its key</FieldLabel>
        <Select value={form.keyKind} onValueChange={(value) => set({ keyKind: value as OwnApiForm["keyKind"], keyName: "", key: "" })}>
          <SelectTrigger id="own-api-kind" className="w-full" aria-describedby="own-api-kind-hint"><SelectValue /></SelectTrigger>
          <SelectContent>
            {KEY_KINDS.map((k) => <SelectItem key={k.value} value={k.value}>{k.label}</SelectItem>)}
          </SelectContent>
        </Select>
        <FieldDescription id="own-api-kind-hint">{kind.hint}</FieldDescription>
      </Field>
      <KeyFields form={form} saved={saved} set={set} />

      <Field>
        <FieldLabel htmlFor="own-api-docs">Link to its documentation (optional)</FieldLabel>
        <Input id="own-api-docs" type="url" inputMode="url" value={form.docsUrl} onChange={(e) => set({ docsUrl: e.target.value })} placeholder="https://api.example.com/openapi.json" autoComplete="off" />
        <FieldDescription>Best is its OpenAPI description. Leave it empty and BotDesk looks for one.</FieldDescription>
      </Field>
      <Field>
        <FieldLabel htmlFor="own-api-about">What should bots know about it? (optional)</FieldLabel>
        <Textarea id="own-api-about" value={form.about} onChange={(e) => set({ about: e.target.value })} placeholder="Prices are in cents. Order numbers start with A-." maxLength={1000} rows={2} />
      </Field>

      <TryIt form={form} saved={saved} />

      <Alert>
        <TriangleAlert />
        <AlertDescription>
          A bot with this app can read everything this key can, for anyone who talks to that bot. Whether it asks before it changes something depends on its security level. On Autonomous it asks when the request says in English that it deletes something or moves money, like “delete” or “refund”, and before any change once it has read something from outside. Other changes it makes by itself, like a cancellation or a message to a customer. On Full access it never asks. For bots that only look things up, use a key that can only read.
        </AlertDescription>
      </Alert>

      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <DialogFooter className="sticky -bottom-4 bg-muted">
        <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={saving || isMissing(form, saved)}>{saving ? (saved ? "Saving…" : "Connecting…") : saved ? "Save" : "Connect"}</Button>
      </DialogFooter>
    </form>
  );
}

const NAMES = {
  header: { label: "Header name", placeholder: "X-API-Key" },
  query: { label: "Parameter name", placeholder: "api_key" },
  basic: { label: "User name", placeholder: "" },
} as const;

/** What this kind of key needs. While editing, an empty key keeps the saved one, unless the app is in another place now. */
function KeyFields({ form, saved, set }: { form: OwnApiForm; saved: OwnApi | null; set: (change: Partial<OwnApiForm>) => void }) {
  if (form.keyKind === "none") return null;
  const named = form.keyKind === "bearer" ? null : NAMES[form.keyKind];
  const isBasic = form.keyKind === "basic";
  const kept = keepsKey(form, saved);
  return (
    <div className="grid gap-5 sm:grid-cols-2 sm:gap-3">
      {named && (
        <Field>
          <FieldLabel htmlFor="own-api-key-name">{named.label}</FieldLabel>
          <Input id="own-api-key-name" value={form.keyName} onChange={(e) => set({ keyName: e.target.value })} placeholder={isBasic && kept ? "Saved" : named.placeholder} autoComplete="off" required={!isBasic} />
        </Field>
      )}
      <Field className={named ? undefined : "sm:col-span-2"}>
        <FieldLabel htmlFor="own-api-key">{isBasic ? "Password" : "Key"}</FieldLabel>
        <Input id="own-api-key" type="password" value={form.key} onChange={(e) => set({ key: e.target.value })} placeholder={kept ? "Saved" : ""} autoComplete="off" aria-describedby="own-api-key-note" />
      </Field>
      <FieldDescription id="own-api-key-note" className="sm:col-span-2">
        {kept
          ? "Leave it empty to keep the saved one."
          : saved && saved.keyKind !== "none"
            ? "This is another place, so it needs its key again."
            : "Kept encrypted. Nobody can read it back, bots included."}
        {losesBots(form, saved) && " Bots that use this app now lose it: choose them again in their Tools."}
      </FieldDescription>
    </div>
  );
}

/** One question to the app before saving, so a wrong address or key shows here and not in a bot's work. */
function TryIt({ form, saved }: { form: OwnApiForm; saved: OwnApi | null }) {
  const [path, setPath] = useState("");
  const [asking, setAsking] = useState(false);
  const [last, setLast] = useState<{ about: string; test: OwnApiTest } | null>(null);
  const answer = last?.about === askedOf(form, path) ? last.test : null;

  async function ask() {
    const about = askedOf(form, path);
    setAsking(true);
    setLast(null);
    const result = await actions.testOwnApi(inputOf(form), path.trim(), saved?.id);
    setAsking(false);
    setLast({ about, test: result.ok ? result.test : { outcome: "error", message: result.error } });
  }

  const works = answer?.outcome === "answered";
  return (
    <Field>
      <FieldLabel htmlFor="own-api-path">Try it (optional)</FieldLabel>
      <InputGroup>
        <InputGroupInput
          id="own-api-path"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          // Enter asks the app; it mustn't save the form.
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            if (!asking && !isMissing(form, saved)) void ask();
          }}
          placeholder="/orders"
          autoComplete="off"
        />
        <InputGroupAddon align="inline-end">
          <InputGroupButton onClick={() => void ask()} disabled={asking || isMissing(form, saved)}>{asking ? "Asking…" : "Try it"}</InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
      <FieldDescription>Something under its address that only reads. BotDesk asks for it once and shows you what came of it.</FieldDescription>
      <div role="status">
        {answer && (
          <p className={works ? "flex items-start gap-2 text-sm text-success" : "flex items-start gap-2 text-sm text-destructive"}>
            {works ? <CircleCheck className="mt-0.5 size-4 shrink-0" aria-hidden /> : <CircleX className="mt-0.5 size-4 shrink-0" aria-hidden />}
            <span className="min-w-0 break-words">{answer.message}</span>
          </p>
        )}
      </div>
    </Field>
  );
}
