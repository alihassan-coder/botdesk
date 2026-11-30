import { PageSkeleton } from "@/components/page-skeletons";

/**
 * Any page in the app while it's on its way (a link clicked before its prefetch finished):
 * a page header and content blocks, instead of the old page frozen or a blank one.
 * Chats and settings sections have their own, in their shape.
 */
export default function AppLoading() {
  return <PageSkeleton />;
}
