import { type DesktopRelease, formatReleaseDate } from "@/lib/desktop-release";
import { ProductTour } from "./app-window/product-tour";
import { DownloadButton } from "./download-button";
import { DownloadsFacts } from "./downloads-facts";
import { DownloadsHelp } from "./downloads-help";
import { DownloadsTextLink } from "./downloads-text-link";
import { DownloadsWays } from "./downloads-ways";
import { OnlineStop } from "./online-stop";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { SystemChoices } from "./system-choices";

/**
 * /downloads: the desktop app for this computer in one click, every system with its builds and
 * install steps, what the app is, the other ways to use BotDesk, and where the releases live.
 * Built from the newest GitHub release; when GitHub can't be reached, every download points at
 * the releases page instead.
 */
export function DownloadsPage({ release }: { release: DesktopRelease | null }) {
  return (
    <>
      <SiteHeader />
      <main>
        {/* The window runs off the field's foot: the page cuts it, as a photo of a screen would. */}
        <section aria-labelledby="downloads-title" className="site-field overflow-hidden">
          <div className="mx-auto max-w-[1200px] px-6 pt-10 sm:px-8 sm:pt-16">
            <div className="mx-auto flex max-w-[900px] flex-col items-center text-center">
              <h1 id="downloads-title" className="site-display">
                BotDesk on your desktop
                <OnlineStop />
              </h1>
              <p className="site-lead mt-6 max-w-[40ch] text-(--site-field-muted)">
                Your whole team in its own window, and a notification the moment a bot needs you.
              </p>
              <DownloadButton release={release} tone="onField" downloadsPath="" align="center" className="mt-9" />
            </div>
            <ProductTour tone="onField" className="mt-10 -mb-16 sm:mt-14 md:-mb-24" />
          </div>
        </section>

        <section id="systems" aria-labelledby="systems-title" className="scroll-mt-4 py-20 sm:py-28">
          <div className="mx-auto max-w-[1200px] px-6 sm:px-8">
            <div className="flex flex-wrap items-end justify-between gap-x-12 gap-y-3">
              <h2 id="systems-title" className="site-heading">
                Pick your system
              </h2>
              <p className="text-[16px] text-(--site-muted)">
                {release ? (
                  <>
                    Version {release.version}, released {formatReleaseDate(release.publishedAt)}.{" "}
                    <DownloadsTextLink href={release.notesUrl}>Release notes</DownloadsTextLink>
                  </>
                ) : (
                  "Each download opens the releases page on GitHub."
                )}
              </p>
            </div>
            <div className="mt-12 sm:mt-14">
              <SystemChoices release={release} />
            </div>
          </div>
        </section>

        <DownloadsFacts />
        <DownloadsWays />
        <DownloadsHelp />
      </main>
      <SiteFooter />
    </>
  );
}
