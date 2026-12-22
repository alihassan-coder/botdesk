import { useId, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Switch } from "@/components/ui/switch";
import { actions, useCurrentUser, useDailyEmail } from "@/data/store";
import { fromUtcMinute, toUtcMinute } from "@/lib/away";
import { useUtcOffset } from "./use-utc-offset";

/** When the email goes out until you pick another time. */
export const DEFAULT_EMAIL_TIME = "08:00";

/** Anyone could sign up with your address, so nothing goes to it before you've opened the link. */
export const confirmFirst = (address: string) => `Check your inbox: we sent a link to ${address}. Your daily email starts once you open it.`;

/** On the report: get this by email every day. Not there when this server can't send email. */
export function DailyEmailSwitch() {
  const email = useDailyEmail();
  const { email: address } = useCurrentUser();
  const offset = useUtcOffset();
  const id = useId();
  const [saving, setSaving] = useState(false);
  if (!email?.available || offset === null) return null;
  const on = email.minute !== null;

  async function change(next: boolean) {
    if (offset === null) return;
    setSaving(true);
    const result = await actions.saveDailyEmail(next ? toUtcMinute(DEFAULT_EMAIL_TIME, offset) : null);
    setSaving(false);
    if (!result.ok) toast.error(result.error);
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Switch id={id} size="sm" checked={on} disabled={saving} onCheckedChange={(next) => void change(next)} />
      <label htmlFor={id} className="text-muted-foreground">Email me this every day at {email.minute === null ? DEFAULT_EMAIL_TIME : fromUtcMinute(email.minute, offset)}</label>
      {on && <Link href="/settings/notifications" className="underline-offset-4 hover:underline">Change</Link>}
      {on && !email.confirmed && <p role="status" className="basis-full text-muted-foreground">{confirmFirst(address)}</p>}
    </div>
  );
}
