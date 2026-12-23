import type { DesktopRelease } from "@/lib/desktop-release";
import { AiPicker } from "./ai-picker";

/** Your own AI: what you have decides how you start, what it costs and when the bots work. */
export function AiSection({ release }: { release: DesktopRelease | null }) {
  return (
    <section aria-labelledby="ai-title" className="py-24 sm:py-32">
      <div className="mx-auto max-w-[1200px] px-4 sm:px-8">
        <div className="grid gap-x-14 gap-y-6 max-sm:px-2 lg:grid-cols-12 lg:items-end">
          <h2 id="ai-title" className="site-heading lg:col-span-6">
            Bring the AI you already pay for.
          </h2>
          <p className="site-body max-w-[52ch] text-(--site-muted) lg:col-span-6">
            BotDesk is free and has no paid version. The bots think with an AI you choose, and that&apos;s all you pay for.
            What do you have?
          </p>
        </div>
        <AiPicker release={release} />
      </div>
    </section>
  );
}
