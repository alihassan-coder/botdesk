"use client";

import Link from "next/link";
import { type ReactNode, useState } from "react";
import { Button } from "@/components/ui/button";
import { type DesktopFile, type DesktopRelease, downloadPath, recommendedDownload } from "@/lib/desktop-release";
import { formatBytes } from "@/lib/format";
import { cn } from "@/lib/utils";
import { CTA } from "./cta";
import { SYSTEMS } from "./desktop-systems";
import { LINKS } from "./links";
import { SystemIcon } from "./system-icon";
import { useDetectedSystem } from "./use-detected-system";

type Tone = "onField" | "onGround";

interface DownloadButtonProps {
  release: DesktopRelease | null;
  /** On an Ultramarine field, or on the page. */
  tone: Tone;
  /** Where every download is listed: "" on /downloads itself, "/downloads" anywhere else. */
  downloadsPath: string;
  /** Under a centred heading, the button and its note centre too. */
  align?: "start" | "center";
  className?: string;
}

const NOTE: Record<Tone, string> = { onField: "text-(--site-field-muted)", onGround: "text-(--site-muted)" };
const NOTE_LINK: Record<Tone, string> = {
  onField: "font-medium text-white underline underline-offset-3 hover:no-underline",
  onGround: "font-medium text-(--site-accent) underline underline-offset-3 hover:no-underline",
};

/**
 * The one download a visitor most likely wants: the installer for their system, with the
 * system's other build offered under it. Each links to its stable /downloads/<build> address,
 * which hands over that build from the newest GitHub release at the moment of the click. Until the browser
 * says which system it is (and on a phone, or one nobody can tell), it leads to every download.
 */
export function DownloadButton({ release, tone, downloadsPath, align = "start", className }: DownloadButtonProps) {
  const { system, macChip } = useDetectedSystem();
  const [started, setStarted] = useState<DesktopFile | null>(null);
  const pick = recommendedDownload(release, system, macChip);
  const everyDownload = `${downloadsPath}#systems`;
  const noteLink = NOTE_LINK[tone];

  let button: ReactNode;
  let note: ReactNode;
  if (pick && release) {
    const { file, alternative } = pick;
    button = (
      <a href={downloadPath(file)} onClick={() => setStarted(file)}>
        <SystemIcon system={file.system} />
        Download for {SYSTEMS[file.system].name}
      </a>
    );
    note = started ? (
      <>
        Downloading {started.name}.{" "}
        <Link href={`${downloadsPath}#${started.system}`} className={noteLink}>
          How to install it
        </Link>
      </>
    ) : (
      <>
        Version {release.version} for {SYSTEMS[file.system].builds[file.variant]?.forWhom}, {formatBytes(file.size)}.
        {alternative && (
          <a href={downloadPath(alternative)} onClick={() => setStarted(alternative)} className={cn(noteLink, "mt-1 block w-fit", align === "center" && "mx-auto")}>
            {SYSTEMS[alternative.system].builds[alternative.variant]?.offer}
          </a>
        )}
      </>
    );
  } else if (!release) {
    // GitHub couldn't be reached: its releases page has every installer.
    button = <a href={LINKS.releases}>Get BotDesk on GitHub</a>;
    note = "Free for Windows, macOS and Linux.";
  } else if (system === "mobile") {
    button = <Link href={everyDownload}>See every download</Link>;
    note = "The desktop app is for computers. Open this page on yours to download it.";
  } else {
    // Before the browser says which system this is, or when it can't tell.
    button = <Link href={everyDownload}>Download BotDesk</Link>;
    note = `Version ${release.version}, free for Windows, macOS and Linux.`;
  }

  return (
    <div className={cn(align === "center" && "flex flex-col items-center text-center", className)}>
      <Button asChild className={CTA[tone].primary}>
        {button}
      </Button>
      <p aria-live="polite" className={cn("mt-4 min-h-[3em] text-[15px] leading-normal", NOTE[tone])}>
        {note}
      </p>
    </div>
  );
}
