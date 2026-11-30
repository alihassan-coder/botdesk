import { ChatSkeleton } from "@/components/page-skeletons";

/** Moving to another chat before it has arrived: the chat's shape, not a generic page. */
export default function ChatLoading() {
  return <ChatSkeleton />;
}
