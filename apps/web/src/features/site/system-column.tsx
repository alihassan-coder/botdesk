import type { DesktopRelease, DesktopSystem, DesktopVariant } from "@/lib/desktop-release";
import { cn } from "@/lib/utils";
import { type Build, SYSTEMS } from "./desktop-systems";
import { DownloadsBuildLink } from "./downloads-build-link";
import { DownloadsInstallSteps } from "./downloads-install-steps";
import { SystemIcon } from "./system-icon";

interface SystemColumnProps {
  system: DesktopSystem;
  release: DesktopRelease | null;
  /** The visitor's own system, marked with the online light. */
  here: boolean;
  stepsOpen: boolean;
  onStepsOpenChange: (open: boolean) => void;
}

/**
 * One system on /downloads: a card with what it runs on and each build as a download, and under it
 * the install steps, folded. On wide screens the cards share one row and the steps another (a
 * subgrid), so the cards stay the same height while one system's steps are open.
 */
export function SystemColumn({ system, release, here, stepsOpen, onStepsOpenChange }: SystemColumnProps) {
  const info = SYSTEMS[system];
  const builds = Object.entries(info.builds) as [DesktopVariant, Build][];
  const frame = here ? "border-(--site-ink)/30" : "border-(--site-line)";

  return (
    <section
      id={system}
      aria-labelledby={`${system}-title`}
      className="flex scroll-mt-6 flex-col lg:row-span-2 lg:grid lg:grid-rows-subgrid"
    >
      <div className={cn("flex flex-col rounded-t-3xl border border-b-0 bg-(--site-panel) p-6 xl:p-7", frame)}>
        <div className="flex h-12 items-start justify-between gap-4">
          <SystemIcon system={system} className="size-11" />
          {here && (
            <p className="inline-flex items-center gap-2 rounded-full border border-(--site-line) bg-(--site-sunken) px-3 py-1 text-[13px] font-medium">
              <span aria-hidden className="size-2 rounded-full bg-(--site-online)" />
              This computer
            </p>
          )}
        </div>
        <h3 id={`${system}-title`} className="mt-6 text-[32px] leading-none font-extrabold tracking-[-0.03em] sm:mt-8">
          {info.name}
        </h3>
        <p className="mt-2.5 text-[16px] text-(--site-muted)">{info.runsOn}</p>

        <ul className="mt-7 flex flex-col gap-2.5">
          {builds.map(([variant, build]) => (
            <li key={variant}>
              <DownloadsBuildLink
                system={system}
                build={build}
                file={release?.files.find((each) => each.system === system && each.variant === variant)}
              />
            </li>
          ))}
        </ul>
        {/* At the card's foot, so the notes line up across the row whatever the number of builds. */}
        <p className="mt-auto pt-6 text-[14px] leading-relaxed text-(--site-muted)">{info.note}</p>
      </div>

      <DownloadsInstallSteps
        system={system}
        open={stepsOpen}
        onOpenChange={onStepsOpenChange}
        className={cn("rounded-b-3xl border bg-(--site-sunken) lg:self-start", frame)}
      />
    </section>
  );
}
