import type { Metadata } from "next";
import { AppearanceSettings } from "@/features/settings/appearance-settings";
import { ProfileSettings } from "@/features/settings/profile-settings";

export const metadata: Metadata = { title: "You · Settings" };

export default function YouSettingsPage() {
  return (
    <div className="flex flex-col gap-8">
      <ProfileSettings />
      <AppearanceSettings />
    </div>
  );
}
