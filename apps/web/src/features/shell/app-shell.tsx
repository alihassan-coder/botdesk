"use client";

import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { useStoredState } from "@/hooks/use-stored-state";
import { CommandPalette } from "@/features/command-palette/command-palette";
import { useApplySavedAccent } from "@/features/settings/accent";
import { AppSidebar } from "./app-sidebar";
import { AuthGate } from "./auth-gate";
import { DatabaseNotice } from "./database-notice";
import { DesktopApprovals } from "./desktop-approvals";
import { GuestBanner } from "./guest-banner";
import { PhoneNotifications } from "./phone-notifications";
import { UpdateBanner } from "./update-banner";

/**
 * The frame around every signed-in page: the bot sidebar on the left, the page on the right.
 * The sidebar collapses to an icon rail (remembered in this browser); on phones it's a sheet.
 * Nothing renders until you're signed in (AuthGate). In the desktop app it also reports waiting
 * approvals to the taskbar and as notifications (DesktopApprovals), and says when its own update
 * is downloading or ready (UpdateBanner). PhoneNotifications does the same for phones (ADR 0048).
 * The page keeps clear of a phone's notch and home bar (`py-safe`).
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  useApplySavedAccent();
  const [sidebarOpen, setSidebarOpen] = useStoredState("botdesk.sidebar.open", true);

  return (
    <AuthGate>
      <SidebarProvider
        open={sidebarOpen}
        onOpenChange={setSidebarOpen}
        style={{ "--sidebar-width": "17.5rem", "--sidebar-width-icon": "3rem" } as React.CSSProperties}
        className="h-svh py-safe"
      >
        <AppSidebar />
        {/* `clip`, not `hidden`: a hidden box still slides when something in it takes the focus. */}
        <SidebarInset className="min-w-0 overflow-clip">
          <GuestBanner />
          <DatabaseNotice />
          <UpdateBanner />
          {/* The page fills what's left under the banners. */}
          <div className="min-h-0 flex-1">{children}</div>
        </SidebarInset>
        <CommandPalette />
        <DesktopApprovals />
        <PhoneNotifications />
      </SidebarProvider>
    </AuthGate>
  );
}
