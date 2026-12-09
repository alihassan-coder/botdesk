import Link from "next/link";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * A link in running text on /downloads: in the text's own colour with an underline (never the
 * accent, which reads as lilac on the dark page), tall enough to tap. Pages of this site go
 * through next/link; GitHub and anchors on this page are plain links.
 */
export function DownloadsTextLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  const classes = cn(
    "inline-flex min-h-11 items-center font-medium text-(--site-ink) underline decoration-(--site-ink)/35 transition-colors hover:decoration-(--site-ink)",
    className,
  );
  return href.startsWith("/") ? (
    <Link href={href} className={classes}>
      {children}
    </Link>
  ) : (
    <a href={href} className={classes}>
      {children}
    </a>
  );
}
