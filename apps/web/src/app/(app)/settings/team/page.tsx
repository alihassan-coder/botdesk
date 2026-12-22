import type { Metadata } from "next";
import { MembersSettings } from "@/features/settings/members-settings";
import { OrganizationSettings } from "@/features/settings/organization-settings";

export const metadata: Metadata = { title: "Your team · Settings" };

export default function TeamSettingsPage() {
  return (
    <div className="flex flex-col gap-8">
      <MembersSettings />
      <OrganizationSettings />
    </div>
  );
}
