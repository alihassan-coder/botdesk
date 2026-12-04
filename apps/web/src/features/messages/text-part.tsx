import { Bubble, BubbleContent } from "@/components/ui/bubble";
import type { TextPart as TextPartData } from "@/data/types";
import { splitLinks } from "@/lib/links";
import { splitMentions } from "@/lib/mentions";
import { MarkdownText } from "./markdown";
import { useSmoothText } from "./use-smooth-text";

/**
 * A chat bubble. Yours sit on the right in black; everyone else's on the left in grey.
 * Bots write markdown (lists, code, tables), so theirs is formatted; people's shows as typed.
 */
export function TextPart({
  part,
  isOwn,
  isBot,
  isStreaming,
  slashCommand,
}: {
  part: TextPartData;
  isOwn: boolean;
  isBot: boolean;
  isStreaming?: boolean;
  /** Sent with this slash command: its `/name` at the start stands out like an @handle. */
  slashCommand?: string;
}) {
  // Words arrive in clumps; a bot's streaming reply flows them in at the pace they come.
  const { text, revealing } = useSmoothText(part.text, Boolean(isBot && isStreaming));
  // A streaming reply starts empty; the typing dots in the message show until words arrive.
  if (!part.text) return null;

  return (
    <Bubble variant={isOwn ? "default" : "muted"} align={isOwn ? "end" : "start"} className="max-w-[min(80%,560px)]">
      <BubbleContent className={isBot ? "rounded-2xl px-3.5 py-2.5 text-[14px]" : "rounded-2xl px-3.5 py-2 text-[14px] whitespace-pre-wrap"}>
        {isBot ? <MarkdownText text={text} streaming={revealing} /> : withCommand(part.text, isOwn, slashCommand)}
      </BubbleContent>
    </Bubble>
  );
}

/** The leading `/name` of a message sent with a slash command, styled like an @handle. */
function withCommand(text: string, isOwn: boolean, command?: string) {
  const head = command ? `/${command}` : "";
  if (!head || text.slice(0, head.length).toLowerCase() !== head) return withMentions(text, isOwn);
  return [
    <span key="command" className={isOwn ? "font-semibold" : "font-medium text-brand"}>
      {text.slice(0, head.length)}
    </span>,
    ...withMentions(text.slice(head.length), isOwn),
  ];
}

/**
 * Shows @handles in the brand colour (bold on your own black bubble) so you can see who was pulled in,
 * and web addresses as links that open in a new tab (underlined in the bubble's own colour on yours:
 * the brand colour is hard to read on black). Long addresses wrap inside the bubble.
 */
function withMentions(text: string, isOwn: boolean) {
  return splitLinks(text).flatMap((piece, i) =>
    piece.href ? (
      <a
        key={i}
        href={piece.href}
        target="_blank"
        rel="noopener noreferrer nofollow"
        className={`font-medium underline underline-offset-2 [overflow-wrap:anywhere] ${isOwn ? "" : "text-brand"}`}
      >
        {piece.text}
      </a>
    ) : (
      splitMentions(piece.text).map((part, j) =>
        part.isMention ? (
          <span key={`${i}-${j}`} className={isOwn ? "font-semibold" : "font-medium text-brand"}>
            {part.text}
          </span>
        ) : (
          part.text
        ),
      )
    ),
  );
}
