import { Suspense } from "react";
import type { Metadata } from "next";
import { SettingsSectionSkeleton } from "@/components/page-skeletons";
import { MemorySettings } from "@/features/settings/memory-settings";

export const metadata: Metadata = { title: "Memory · Settings" };

const one = (value: string | string[] | undefined) => (typeof value === "string" && value ? value : undefined);

/* `/forget` in a chat opens ?botId=…&q=…: that bot's memories, searched. Search params resolve inside <Suspense>. */
export default function MemorySettingsPage({ searchParams }: PageProps<"/settings/memory">) {
  return (
    <Suspense fallback={<SettingsSectionSkeleton />}>
      {searchParams.then((params) => <MemorySettings botId={one(params.botId)} query={one(params.q)} />)}
    </Suspense>
  );
}
