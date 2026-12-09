import { Download } from "lucide-react";
import Link from "next/link";
import { siGithub } from "simple-icons";
import { BotdeskLockup } from "@/features/shell/logo";
import { LINKS } from "./links";
import { ThemeToggle } from "./theme-toggle";

const NAV_LINK =
  "site-press inline-flex h-11 items-center gap-2 rounded-full px-3.5 text-[15px] font-medium text-white/85 hover:bg-white/10 hover:text-white";

/** GitHub's mark (simple-icons, CC0), in the text's colour. */
export function GithubMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={className} fill="currentColor">
      <path d={siGithub.path} />
    </svg>
  );
}

/**
 * The top of the landing page, on the hero's field: the logo, the desktop app, the docs and code,
 * sign in, and the theme. The download hides on phones, which can't install it.
 */
export function SiteHeader() {
  return (
    <header className="site-field">
      <div className="mx-auto flex h-20 max-w-[1200px] items-center gap-1 px-6 sm:px-8">
        <Link href="/" className="-ml-1 mr-auto rounded-lg p-1">
          {/* On the field the light is white, as on the app icon. */}
          <BotdeskLockup monochrome className="h-[26px] text-white" />
        </Link>
        <nav aria-label="Site" className="flex items-center gap-0.5">
          <Link href={LINKS.downloads} className={`${NAV_LINK} max-sm:hidden`}>
            <Download className="size-[18px]" aria-hidden />
            Download
          </Link>
          <a href={LINKS.docs} className={`${NAV_LINK} max-sm:hidden`}>
            Docs
          </a>
          <a href={LINKS.github} className={NAV_LINK} aria-label="BotDesk on GitHub">
            <GithubMark className="size-[18px]" />
            <span className="max-sm:hidden">GitHub</span>
          </a>
          <Link href={LINKS.signIn} className={NAV_LINK}>
            Sign in
          </Link>
          <ThemeToggle className="text-white/85 hover:bg-white/10 hover:text-white" />
        </nav>
      </div>
    </header>
  );
}
