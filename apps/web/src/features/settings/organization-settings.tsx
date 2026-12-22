"use client";

import { useState, useTransition } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { pluralize } from "@/lib/format";
import { finishSlug, slugWhileTyping } from "@/lib/handle";
import { actions, useBots, useOrg, useUsers } from "@/data/store";
import { OrgAvatar } from "@/features/shell/org-avatar";
import { SettingsSection } from "./settings-shell";

/** Settings → Your team, under its people: the org's name and address. */
export function OrganizationSettings() {
  const org = useOrg();
  const users = useUsers();
  const bots = useBots();
  const [name, setName] = useState(org.name);
  const [slug, setSlug] = useState(org.slug);
  const [saving, startSaving] = useTransition();
  const finalSlug = finishSlug(slug);
  const changed = name.trim() !== org.name || finalSlug !== org.slug;
  const valid = name.trim().length > 0 && finalSlug.length > 0;

  return (
    <div className="flex flex-col gap-8">
      <SettingsSection title="Organization" description="Everything your team shares: bots, chats, apps, keys and budgets.">
        <div className="flex items-center gap-4">
          <OrgAvatar name={name || org.name} className="size-14 rounded-2xl text-xl" />
          <div>
            <p className="font-medium">{org.name}</p>
            <p className="text-sm text-muted-foreground">
              {pluralize(users.length, "person", "people")} · {pluralize(bots.length, "bot")}
            </p>
          </div>
        </div>
        <form
          className="max-w-md"
          onSubmit={(e) => {
            e.preventDefault();
            startSaving(async () => {
              // Send only what changed, so an unchanged address is never re-checked.
              const patch = { ...(name.trim() !== org.name && { name: name.trim() }), ...(finalSlug !== org.slug && { slug: finalSlug }) };
              const result = await actions.updateOrg(patch);
              if (!result.ok) return void toast.error(result.error);
              setSlug(finalSlug);
              toast.success("Organization saved");
            });
          }}
        >
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="org-name">Name</FieldLabel>
              <Input id="org-name" value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field>
              <FieldLabel htmlFor="org-slug">Address</FieldLabel>
              <Input id="org-slug" value={slug} onChange={(e) => setSlug(slugWhileTyping(e.target.value))} />
              <FieldDescription>botdesk.app/{finalSlug || "…"}. Lowercase letters, numbers and dashes.</FieldDescription>
            </Field>
            <Button type="submit" disabled={!changed || !valid || saving} className="w-fit">{saving ? "Saving…" : "Save changes"}</Button>
          </FieldGroup>
        </form>
      </SettingsSection>
    </div>
  );
}
