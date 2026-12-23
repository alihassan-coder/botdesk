"use client";

import { useEffect, useState } from "react";
import { Laptop, Smartphone } from "lucide-react";
import { toast } from "sonner";
import { TimeAgo } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { actions, useAuthStatus, usePush, type ActionResult } from "@/data/store";
import type { PushDevice, PushKinds, PushSettings } from "@/data/types";
import { useMounted } from "@/hooks/use-mounted";
import { deviceKind, isInstalled, pushSupport, type DeviceKind, type PushSupport } from "@/lib/push";
import { AddressForYourPhone, HomeScreenSteps, InstallOnThisPhone } from "./get-on-phone";
import { SettingsSection } from "./settings-shell";

const isPhone = (device: PushDevice) => /iPhone|iPad|Android/.test(device.name);

/**
 * Settings → Notifications: BotDesk on your phone (ADR 0048). Switch this device on, choose what to hear
 * about, see which devices hear it. An iPhone first needs BotDesk on its home screen, so there it says how.
 */
export function PushSettingsSection() {
  const push = usePush();
  const mounted = useMounted(); // what this device can do is only known in the browser
  const signedIn = useAuthStatus() === "signed-in";
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!signedIn) return; // reloaded: the page is here before the session is (`AuthGate`)
    let left = false;
    void actions.loadPush().then((result) => {
      if (!left) setProblem(result.ok ? null : result.error);
    });
    return () => {
      left = true;
    };
  }, [signedIn]);

  return (
    <SettingsSection title="On your phone" description="When a bot needs your yes, your phone buzzes. Tap it, see exactly what the bot wants to do, and decide.">
      {problem && !push ? (
        <p role="alert" className="text-sm text-destructive">{problem}</p>
      ) : !push || !mounted ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : (
        <Push push={push} />
      )}
    </SettingsSection>
  );
}

function Push({ push }: { push: PushSettings }) {
  const kind = deviceKind();
  const { support, look } = usePushSupport();
  const others = push.devices.filter((device) => !device.thisDevice);

  return (
    <div className="flex flex-col gap-8">
      {support === "home-screen-first" ? <HomeScreenSteps /> : <ThisDevice push={push} kind={kind} support={support} onAnswered={look} />}
      {kind === "android" && !isInstalled() && support !== "not-secure" && <InstallOnThisPhone />}
      {kind === "computer" && support !== "not-secure" && !push.devices.some(isPhone) && <AddressForYourPhone />}
      {push.devices.length > 0 && <Kinds kinds={push.kinds} />}
      {others.length > 0 && <OtherDevices devices={others} />}
    </div>
  );
}

/** What this browser allows, looked at again when you come back from its settings. */
function usePushSupport() {
  const [support, setSupport] = useState<PushSupport>(pushSupport);
  useEffect(() => {
    const look = () => setSupport(pushSupport());
    window.addEventListener("focus", look);
    return () => window.removeEventListener("focus", look);
  }, []);
  return { support, look: () => setSupport(pushSupport()) };
}

const CANNOT: Record<Exclude<PushSupport, "ready" | "home-screen-first" | "blocked">, string> = {
  unsupported: "This browser can't show notifications from a website. Chrome, Edge, Firefox and Safari can, but not in a private window.",
  "not-secure": "Phones and browsers only allow notifications from a secure address, one that starts with https. Whoever runs this BotDesk can set that up.",
  "desktop-app": "The BotDesk app on this computer tells you by itself while it's running. Your phone is for when you're not here.",
};

const UNBLOCK: Record<DeviceKind, string> = {
  iphone: "Open the iPhone's Settings, then Notifications, then BotDesk, and allow them. Then come back here.",
  android: "Hold the BotDesk icon and open App info, then Notifications. In a browser tab, tap the icon left of the address, then Permissions. Then come back here.",
  computer: "Click the icon left of the address and allow notifications for this site. Then come back here.",
};

const THIS: Record<DeviceKind, { name: string; asks: string }> = {
  iphone: { name: "this iPhone", asks: "Your iPhone asks once if that's OK." },
  android: { name: "this phone", asks: "Your phone asks once if that's OK." },
  computer: { name: "this computer", asks: "Your browser asks once if that's OK." },
};

function ThisDevice({ push, kind, support, onAnswered }: { push: PushSettings; kind: DeviceKind; support: PushSupport; onAnswered: () => void }) {
  const [busy, setBusy] = useState<"switch" | "test" | null>(null);
  const here = push.devices.find((device) => device.thisDevice);
  if (support === "blocked") {
    return (
      <div role="status" className="max-w-md text-sm">
        <p className="font-medium">Notifications from BotDesk are blocked on {THIS[kind].name}.</p>
        <p className="mt-1 text-muted-foreground">{UNBLOCK[kind]}</p>
      </div>
    );
  }
  if (support !== "ready") return support === "home-screen-first" ? null : <p className="max-w-md text-sm text-muted-foreground">{CANNOT[support]}</p>;

  async function run(what: "switch" | "test", action: Promise<ActionResult>, said: string) {
    setBusy(what);
    const result = await action;
    setBusy(null);
    onAnswered();
    if (result.ok) toast.success(said);
    else toast.error(result.error);
  }

  return (
    <div className="flex max-w-md flex-col items-start gap-4">
      <Field orientation="horizontal">
        <FieldContent>
          <FieldLabel htmlFor="push-here">Tell me on {THIS[kind].name}</FieldLabel>
          <FieldDescription>{here ? "On until you sign out here. It stays quiet while you're using BotDesk on any screen." : THIS[kind].asks}</FieldDescription>
        </FieldContent>
        <Switch
          id="push-here"
          checked={here !== undefined}
          disabled={busy !== null}
          onCheckedChange={() => void (here ? run("switch", actions.switchOffPush(here.id), "Notifications off here") : run("switch", actions.switchOnPush(), "Notifications on"))}
        />
      </Field>
      {here && (
        <Button variant="outline" className="max-sm:h-11" disabled={busy !== null} onClick={() => void run("test", actions.tryPush(), "Sent. It arrives in a few seconds.")}>
          {busy === "test" && <Spinner />} Send me one to try
        </Button>
      )}
    </div>
  );
}

const KINDS: { id: keyof PushKinds; label: string; hint: string }[] = [
  { id: "approvals", label: "A bot needs my yes", hint: "Only what you can decide, and not when someone already did." },
  { id: "finished", label: "A routine or a long job is done", hint: "Once per job. Quick answers never buzz." },
  { id: "stuck", label: "A bot is stuck or couldn't finish", hint: "So it doesn't wait for you unseen." },
];

function Kinds({ kinds }: { kinds: PushKinds }) {
  async function save(id: keyof PushKinds, on: boolean) {
    const result = await actions.savePushKinds({ [id]: on });
    if (!result.ok) toast.error(result.error);
  }
  return (
    <FieldSet className="max-w-md">
      <FieldLegend className="mb-4">Tell me when</FieldLegend>
      <FieldGroup className="gap-4">
        {KINDS.map(({ id, label, hint }) => (
          <Field key={id} orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor={`push-${id}`}>{label}</FieldLabel>
              <FieldDescription>{hint}</FieldDescription>
            </FieldContent>
            <Switch id={`push-${id}`} checked={kinds[id]} onCheckedChange={(on) => void save(id, on)} />
          </Field>
        ))}
      </FieldGroup>
      <FieldDescription>A lock screen shows the bot&apos;s name and the kind of action. What your messages say stays in BotDesk.</FieldDescription>
    </FieldSet>
  );
}

function OtherDevices({ devices }: { devices: PushDevice[] }) {
  async function switchOff(device: PushDevice) {
    const result = await actions.switchOffPush(device.id);
    if (result.ok) toast.success(`Notifications off on ${device.name}`);
    else toast.error(result.error);
  }
  return (
    <div className="max-w-md">
      <h3 className="text-base font-medium">Also on</h3>
      <ul className="mt-1 divide-y">
        {devices.map((device) => {
          const Icon = isPhone(device) ? Smartphone : Laptop;
          return (
            <li key={device.id} className="flex items-center gap-3 py-2 text-sm">
              <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
              <span className="min-w-0 truncate">{device.name}</span>
              <TimeAgo iso={device.addedAt} className="text-xs text-muted-foreground" />
              <Button variant="ghost" size="sm" className="ml-auto max-sm:h-11" aria-label={`Switch off on ${device.name}`} onClick={() => void switchOff(device)}>
                Switch off
              </Button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
