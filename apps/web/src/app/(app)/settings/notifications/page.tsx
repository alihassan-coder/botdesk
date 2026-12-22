import type { Metadata } from "next";
import { NotificationsSettings } from "@/features/settings/notifications-settings";

export const metadata: Metadata = { title: "Notifications · Settings" };

export default function NotificationsSettingsPage() {
  return <NotificationsSettings />;
}
