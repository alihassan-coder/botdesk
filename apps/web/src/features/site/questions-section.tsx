import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

const QUESTIONS = [
  {
    q: "Does a receipt mean the work is right?",
    a: "No. It says what was looked up and what wasn't, so you know where to look yourself. A sent email or a quote from a web page can be looked up. An opinion can't.",
  },
  {
    q: "Who does the checking?",
    a: "BotDesk looks up what it can by itself, without an AI. If you add an API key, a second AI also reads the bigger work, like something sent, a file made or many sources used, and says what it finds wrong. That can be another company's AI once an owner or admin of your team says yes to it.",
  },
  {
    q: "Can a bot act without asking me?",
    a: "Only as far as you let it. A new bot asks before it changes or sends anything in your apps. You can let it do more, or everything, and you can take that back at any time.",
  },
  {
    q: "Which apps can they use?",
    a: "Gmail, web search, files and a browser of their own come with it. You can connect Google Calendar, Drive, Slack, GitHub, Notion, Linear, HubSpot and more.",
  },
  {
    q: "Does it work when my computer is off?",
    a: "With an API key, yes. With Claude Code, Codex or OpenCode on your computer, no: the work waits, and carries on when the computer is on and the BotDesk app is open.",
  },
  {
    q: "Where does my work live?",
    a: "On the BotDesk server you sign in to: this one, or your own if you'd rather run it yourself. What a bot reads also goes to the AI you chose, because that's what does the thinking.",
  },
];

/** What a careful person asks before trying it. */
export function QuestionsSection() {
  return (
    <section aria-labelledby="questions-title" className="border-t border-(--site-line) py-24 sm:py-32">
      <div className="mx-auto grid max-w-[1200px] gap-x-12 gap-y-10 px-6 sm:px-8 lg:grid-cols-12">
        <h2 id="questions-title" className="site-heading lg:col-span-4">
          Good questions.
        </h2>
        <Accordion type="single" collapsible className="border-t border-(--site-line) lg:col-span-8">
          {QUESTIONS.map(({ q, a }) => (
            <AccordionItem key={q} value={q} className="border-(--site-line) not-last:border-b last:border-b">
              <AccordionTrigger className="py-5 text-[19px] font-semibold hover:no-underline **:data-[slot=accordion-trigger-icon]:size-5 **:data-[slot=accordion-trigger-icon]:text-(--site-muted)">
                {q}
              </AccordionTrigger>
              <AccordionContent className="pb-6 text-[17px] leading-relaxed text-(--site-muted)">
                <p className="max-w-[60ch]">{a}</p>
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </div>
    </section>
  );
}
