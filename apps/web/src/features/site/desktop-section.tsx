import Link from "next/link";
import type { DesktopRelease } from "@/lib/desktop-release";
import { ProductTour } from "./app-window/product-tour";
import { DownloadButton } from "./download-button";
import { LINKS } from "./links";

/**
 * The app itself, after the night: the whole team in a window of its own, as it really looks, with
 * the download for this computer and the way to every other system. The window runs off the
 * field's foot, like the one on /downloads.
 */
export function DesktopSection({ release }: { release: DesktopRelease | null }) {
  return (
    <section id="desktop" aria-labelledby="desktop-title" className="site-field overflow-hidden">
      <div className="mx-auto max-w-[1200px] px-6 pt-24 sm:px-8 sm:pt-32">
        <div className="grid items-end gap-x-12 gap-y-8 lg:grid-cols-12">
          <h2 id="desktop-title" className="site-heading lg:col-span-7">
            Your whole team, on your desktop.
          </h2>
          <div className="lg:col-span-5">
            <p className="site-body text-(--site-field-muted)">
              Get the app for Windows, macOS or Linux. Chat with your bots, approve what they ask and set what each may do, in a
              window of its own. When a bot needs you, a notification says who and what.
            </p>
            <DownloadButton release={release} tone="onField" downloadsPath={LINKS.downloads} className="mt-8" />
            <Link
              href={LINKS.downloads}
              className="site-underline inline-flex min-h-11 items-center text-[16px] font-medium text-white"
            >
              Every system, and how to install it
            </Link>
          </div>
        </div>
        <ProductTour tone="onField" className="mt-14 -mb-16 sm:mt-20 md:-mb-24" />
      </div>
    </section>
  );
}
