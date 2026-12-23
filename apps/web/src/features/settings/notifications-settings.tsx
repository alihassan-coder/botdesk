"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field, FieldContent, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { actions, useAuthStatus, useCurrentUser, useDailyEmail, useIsDemo, useOrg } from "@/data/store";
import { confirmFirst, DEFAULT_EMAIL_TIME } from "@/features/home/daily-email-switch";
import { useUtcOffset } from "@/features/home/use-utc-offset";
import { fromUtcMinute, toUtcMinute } from "@/lib/away";
import { PushSettingsSection } from "./push-settings";
import { SettingsSection } from "./settings-shell";

/** Settings → Notifications: on your phone, and a daily email. */
export function NotificationsSettings() {
  return (
    <div className="flex flex-col gap-8">
      <PushSettingsSection />
      <DailyEmailSettings />
    </div>
  );
}

/** The "While you were away" report as a daily email, off until you switch it on. */
export function DailyEmailSettings() {
  const email = useDailyEmail();
  const isDemo = useIsDemo();
  const offset = useUtcOffset();
  const signedIn = useAuthStatus() === "signed-in";
  const orgId = useOrg().id;
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!signedIn) return; // reloaded, or opened from a link: the page is here before the session is (`AuthGate`)
    let left = false;
    void actions.loadDailyEmail().then((result) => {
      if (!left) setProblem(result.ok ? null : result.error);
    });
    return () => {
      left = true;
    };
  }, [signedIn, orgId]);

  return (
    <SettingsSection title="Daily email" description="What your bots did, what needs you and what didn't work, once a day. Nothing is sent on a day when nothing happened.">
      {isDemo ? (
        <p className="text-sm text-muted-foreground">The demo doesn&apos;t send email. It works once you have an account.</p>
      ) : problem && !email ? (
        <p role="alert" className="text-sm text-destructive">{problem}</p>
      ) : !email || offset === null ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : !email.available ? (
        <p className="text-sm text-muted-foreground">This server can&apos;t send email yet, so there&apos;s nothing to switch on. Whoever runs it can set that up.</p>
      ) : (
        <DailyEmailForm minute={email.minute} confirmed={email.confirmed} offset={offset} />
      )}
    </SettingsSection>
  );
}

function DailyEmailForm({ minute, confirmed, offset }: { minute: number | null; confirmed: boolean; offset: number }) {
  const { email: address } = useCurrentUser();
  const [time, setTime] = useState(minute === null ? DEFAULT_EMAIL_TIME : fromUtcMinute(minute, offset));
  const [saving, setSaving] = useState(false);
  const on = minute !== null;
  const changed = on && time !== "" && toUtcMinute(time, offset) !== minute;

  async function save(next: number | null, said: string) {
    setSaving(true);
    const result = await actions.saveDailyEmail(next);
    setSaving(false);
    if (result.ok) toast.success(said);
    else toast.error(result.error);
  }

  return (
    <div className="flex max-w-md flex-col gap-5">
      <Field orientation="horizontal">
        <FieldContent>
          <FieldLabel htmlFor="daily-email">Email me every day</FieldLabel>
          <FieldDescription>To {address}. Every email has a link that stops them.</FieldDescription>
        </FieldContent>
        <Switch
          id="daily-email"
          checked={on}
          disabled={saving}
          onCheckedChange={(next) => void (next ? save(toUtcMinute(time || DEFAULT_EMAIL_TIME, offset), confirmed ? "Daily email on" : "Check your inbox") : save(null, "Daily email off"))}
        />
      </Field>
      {on && !confirmed && (
        <p role="status" className="text-sm">
          {confirmFirst(address)} No email? Look in spam, or switch it off and on again to get a new link.
        </p>
      )}
      {on && (
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (changed) void save(toUtcMinute(time, offset), "Time saved");
          }}
        >
          <Field className="w-36">
            <FieldLabel htmlFor="daily-email-time">Time</FieldLabel>
            <Input id="daily-email-time" type="time" value={time} onChange={(e) => setTime(e.target.value)} />
          </Field>
          <Button type="submit" variant="outline" disabled={!changed || saving}>Save time</Button>
        </form>
      )}
    </div>
  );
}
