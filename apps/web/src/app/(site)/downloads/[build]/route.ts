import { getLatestDesktopRelease } from "@/features/site/latest-release";
import { LINKS } from "@/features/site/links";
import { COMMAND_ARCHIVE, commandArchive, fileForSlug, LATEST_COMMAND } from "@/lib/desktop-release";

/**
 * `/downloads/<build>` (windows, mac-arm64, mac-x64, linux-appimage, linux-deb): a link that never
 * goes stale. It sends the browser to that build's installer in the newest desktop release, so
 * the buttons, the README and anything else can link here and always get the latest version.
 * An unknown build, or GitHub out of reach, goes to the releases page instead.
 *
 * `/downloads/botdesk-command.tgz` is the `botdesk` command's archive (ADR 0052), which npx gets here. It
 * never leads to a page: npx would take that for the archive.
 */
export async function GET(_request: Request, { params }: { params: Promise<{ build: string }> }) {
  const { build } = await params;
  if (build === COMMAND_ARCHIVE) {
    return Response.redirect(commandArchive(await getLatestDesktopRelease()) ?? LATEST_COMMAND, 302);
  }
  const file = fileForSlug(await getLatestDesktopRelease(), build);
  return Response.redirect(file?.url ?? LINKS.releases, 302);
}
