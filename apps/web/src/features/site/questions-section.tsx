import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

const QUESTIONS = [
  {
    q: "Is BotDesk really free?",
    a: "Yes. It's MIT open source with no paid plans. You pay your AI provider for what your bots use, with your own key.",
  },
  {
    q: "Do I need a server?",
    a: "To use it with your team, yes: BotDesk runs on a server you control. The demo needs nothing; it runs in your browser.",
  },
  {
    q: "Can a bot do something risky without asking?",
    a: "Not unless you allow it. New bots start at Ask before acting, and an owner sets the highest level any bot may have.",
  },
  {
    q: "Which apps can bots use?",
    a: "Gmail, web search, files and a browser of their own today, plus any app with an MCP server. More apps come as plugins.",
  },
  {
    q: "Where does my data live?",
    a: "On your server, in your database. Bots' files can go to your own storage.",
  },
];

/** Questions a team lead asks before trying it. */
export function QuestionsSection() {
  return (
    <section aria-labelledby="questions-title" className="border-t border-(--site-line) py-24 sm:py-32">
      <div className="mx-auto grid max-w-[1200px] gap-x-12 gap-y-10 px-6 sm:px-8 lg:grid-cols-12">
        <h2 id="questions-title" className="site-heading lg:col-span-4">
          Before you try it.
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
