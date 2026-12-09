import { Download, ExternalLink } from "lucide-react";
import { type DesktopFile, type DesktopSystem, downloadPath } from "@/lib/desktop-release";
import { formatBytes } from "@/lib/format";
import { type Build, SYSTEMS } from "./desktop-systems";
import { LINKS } from "./links";

interface DownloadsBuildLinkProps {
  system: DesktopSystem;
  build: Build;
  /** The build in the newest release; missing when GitHub couldn't be reached, so the link opens the releases page. */
  file: DesktopFile | undefined;
}

/**
 * One build of a system as a row to click: its name, who it's for, its size and a download mark.
 * A plain link (not next/link): the stable /downloads/<build> address redirects to the file.
 */
export function DownloadsBuildLink({ system, build, file }: DownloadsBuildLinkProps) {
  const where = file ? formatBytes(file.size) : "On GitHub";
  const Mark = file ? Download : ExternalLink;

  return (
    <a
      href={file ? downloadPath(file) : LINKS.releases}
      aria-label={`Download for ${SYSTEMS[system].name}: ${build.label}, ${build.detail}, ${where}`}
      className="site-press group/build flex min-h-[76px] items-center gap-3 rounded-2xl border border-(--site-line) bg-(--site-ground) py-3 pr-3 pl-4 transition-colors hover:border-(--site-ink)/25 hover:bg-(--site-sunken) xl:pl-5"
    >
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-[17px] leading-snug font-semibold">{build.label}</span>
          <span className="text-[14px] text-(--site-muted) tabular-nums">{where}</span>
        </span>
        <span className="mt-0.5 block text-[14px] leading-snug text-(--site-muted)">{build.detail}</span>
      </span>
      <span
        aria-hidden
        className="grid size-11 shrink-0 place-items-center rounded-full bg-(--site-sunken) text-(--site-ink) transition-colors group-hover/build:bg-(--site-accent) group-hover/build:text-(--site-accent-ink)"
      >
        <Mark className="size-[18px]" />
      </span>
    </a>
  );
}
