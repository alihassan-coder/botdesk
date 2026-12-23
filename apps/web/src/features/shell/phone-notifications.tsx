import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { actions, useApprovals, useAuthStatus, useCurrentUser, useIsDemo, usePush } from "@/data/store";
import { deviceKind, isInstalled, onNotificationOpened, pushSupport } from "@/lib/push";
import "@/lib/install-prompt"; // listens for the browser's offer from the start: it comes once, early

/** How often the server hears that you're using BotDesk, so your phone stays quiet (it forgets after 75 seconds). */
export const LOOKING_EVERY_MS = 30_000;
/** No click, key, scroll or touch for this long: a screen left open isn't someone looking at it. */
export const USED_WITHIN_MS = 60_000;
const READ_AGAIN_MS = 10 * 60_000;
const OFFERED_KEY = "botdesk.push.offered";

/**
 * What notifications on your phone (ADR 0048) need while BotDesk is open: put this device's right, go where
 * a tapped one points, say that you're here, and offer them once on a phone. Renders nothing.
 */
export function PhoneNotifications() {
  const isDemo = useIsDemo();
  const live = useAuthStatus() === "signed-in" && !isDemo;
  const someDeviceIsOn = (usePush()?.devices.length ?? 0) > 0;
  useKeepRight(live);
  useOpenedNotification();
  useSayLooking(live && someDeviceIsOn);
  useOfferOnce(live);
  return null;
}

/** Read again now and then: you may have switched your phone on while this window was open. */
function useKeepRight(live: boolean) {
  useEffect(() => {
    if (!live) return;
    let readAt = 0;
    const read = () => {
      if (document.visibilityState !== "visible" || Date.now() - readAt < READ_AGAIN_MS) return;
      readAt = Date.now();
      void actions.keepPush();
    };
    read();
    document.addEventListener("visibilitychange", read);
    return () => document.removeEventListener("visibilitychange", read);
  }, [live]);
}

function useOpenedNotification() {
  const router = useRouter();
  useEffect(
    () =>
      onNotificationOpened((path) => {
        const org = new URL(path, window.location.origin).searchParams.get("org");
        if (org) void actions.switchOrg(org); // it may be about another of your organizations
        router.push(path);
      }),
    [router],
  );
}

function useSayLooking(active: boolean) {
  useEffect(() => {
    if (!active) return;
    let usedAt = Date.now();
    let saidLooking = false;
    const say = () => {
      const looking = document.visibilityState === "visible" && Date.now() - usedAt < USED_WITHIN_MS;
      if (looking || saidLooking) void actions.saveLooking(looking);
      saidLooking = looking;
    };
    const used = () => {
      usedAt = Date.now();
      if (!saidLooking) say(); // back at it: said at once, not half a minute later
    };
    const seen = () => (document.visibilityState === "visible" ? used() : say());
    say();
    const timer = setInterval(say, LOOKING_EVERY_MS);
    const signs = ["pointerdown", "pointermove", "keydown", "wheel", "touchmove"] as const;
    for (const sign of signs) window.addEventListener(sign, used, { passive: true });
    document.addEventListener("visibilitychange", seen);
    return () => {
      clearInterval(timer);
      for (const sign of signs) window.removeEventListener(sign, used);
      document.removeEventListener("visibilitychange", seen);
    };
  }, [active]);
}

/**
 * On a phone, once and never again: after your first decision there, or when you open BotDesk from the home
 * screen (you put it there for this). Not when they're on already, or this phone can't.
 */
function useOfferOnce(live: boolean) {
  const router = useRouter();
  const push = usePush();
  const me = useCurrentUser().id;
  const approvals = useApprovals();
  const waiting = useRef(new Set<string>());

  useEffect(() => {
    const justDecided = approvals.some((a) => waiting.current.has(a.id) && a.status !== "pending" && a.decidedBy === me);
    waiting.current = new Set(approvals.filter((a) => a.status === "pending").map((a) => a.id));
    if (!live || !push || deviceKind() === "computer" || !(justDecided || isInstalled())) return;
    if (push.devices.some((device) => device.thisDevice) || !["ready", "home-screen-first"].includes(pushSupport())) return;
    if (!offerNow()) return;
    toast("Want your phone to tell you next time?", {
      description: "It buzzes when a bot needs your yes.",
      duration: 20_000,
      action: { label: "Set it up", onClick: () => router.push("/settings/notifications") },
    });
  }, [live, push, approvals, me, router]);
}

/** True the first time on this phone; a browser that can't remember it is never asked. */
function offerNow(): boolean {
  try {
    if (localStorage.getItem(OFFERED_KEY)) return false;
    localStorage.setItem(OFFERED_KEY, "1");
    return true;
  } catch {
    return false;
  }
}
