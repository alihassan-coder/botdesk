import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { actions, useIsReplying } from "@/data/store";
import type { Thread } from "@/data/types";
import { appCommandPath, chatBotId } from "@/lib/slash-commands";

/**
 * App commands are done here, in the app, and never sent to a bot: `/help` opens the list,
 * `/stop` ends the replies, and `/approvals`, `/routine` and `/forget` open their page, the last
 * two for this chat's bot (a group's lead) with your words filled in.
 */
export function useAppSlashCommands(thread: Thread, openHelp: () => void) {
  const router = useRouter();
  const isReplying = useIsReplying(thread.id);

  return function runAppCommand(name: string, args: string) {
    if (name === "help") return openHelp();
    if (name === "stop") {
      if (isReplying) void stopReplies(thread.id);
      else toast("Nothing to stop: no bot is replying here.");
      return;
    }
    const path = appCommandPath(name, args, chatBotId(thread));
    if (path) router.push(path);
  };
}

export async function stopReplies(threadId: string) {
  const result = await actions.stopReplies(threadId);
  if (!result.ok) toast.error(result.error);
}
