import { cacheLife } from "next/cache";
import { type DesktopRelease, fetchDesktopRelease } from "@/lib/desktop-release";

const RELEASES_API = "https://api.github.com/repos/alihassan-coder/botdesk/releases?per_page=30";

/**
 * The newest desktop release on GitHub, for the downloads. Cached and checked again every five
 * minutes, so a new release shows within minutes while GitHub is asked at most 12 times an
 * hour. Set GITHUB_TOKEN (any token, no scopes needed) to lift GitHub's limit of 60 unsigned
 * requests an hour, which a shared host's address can run into. When GitHub can't be reached
 * the pages link to the releases page instead, and it's asked again within a minute.
 */
export async function getLatestDesktopRelease(): Promise<DesktopRelease | null> {
  "use cache";
  const release = await fetchDesktopRelease(RELEASES_API, fetch, process.env.GITHUB_TOKEN);
  if (release) cacheLife({ stale: 300, revalidate: 300, expire: 86_400 });
  else cacheLife("minutes");
  return release;
}
