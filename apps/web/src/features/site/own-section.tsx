import { Button } from "@/components/ui/button";
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockFooter,
  CodeBlockHeader,
  CodeBlockTitle,
} from "@/components/ui/code-block";
import type { ModelProviderKind } from "@/data/types";
import { ProviderIcon } from "@/features/settings/provider-icon";
import { CTA } from "./cta";
import { LINKS } from "./links";
import { GithubMark } from "./site-header";

/* The README's two lines (Self-host it), with its note on a line of its own so nothing scrolls sideways. */
const DOCKER = `cp deploy/.env.example deploy/.env
# then set SECRET_KEY and POSTGRES_PASSWORD in deploy/.env
docker compose -f deploy/docker-compose.yml up -d --build`;

/** The providers Settings → Models & keys offers, by their own marks; "your own server" stays in words. */
const PROVIDERS: { kind: ModelProviderKind; name: string }[] = [
  { kind: "anthropic", name: "Anthropic" },
  { kind: "openai", name: "OpenAI" },
  { kind: "gemini", name: "Google Gemini" },
  { kind: "openrouter", name: "OpenRouter" },
  { kind: "groq", name: "Groq" },
];

const POINTS = [
  ["A budget for each bot.", "It pauses when it reaches it."],
  ["Memory you can read and edit.", ""],
  ["Built for teams.", "Organizations, roles and invites."],
] as const;

/** Yours to keep: the license, the money, the data, and the two lines that run it. */
export function OwnSection() {
  return (
    <section aria-labelledby="own-title" className="py-24 sm:py-32">
      <div className="mx-auto grid max-w-[1200px] gap-x-12 gap-y-14 px-6 sm:px-8 lg:grid-cols-12">
        <div className="lg:col-span-6">
          <h2 id="own-title" className="site-heading">
            Free, open, and yours.
          </h2>
          <p className="site-body mt-6 max-w-[54ch] text-(--site-muted)">
            BotDesk is open source under the MIT license. Run it on your own server, keep your data in your own database, and bring
            your own AI key. You pay your AI provider directly. BotDesk never charges.
          </p>
          <ul className="mt-10 flex flex-col divide-y divide-(--site-line) border-y border-(--site-line)">
            <li className="py-4 text-[17px] leading-snug">
              <span className="font-semibold">Any model.</span>
              <span className="text-(--site-muted)"> Each bot picks its own, with a backup, from these or your own server.</span>
              <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-2">
                {PROVIDERS.map(({ kind, name }) => (
                  <li key={kind} className="flex items-center gap-2 text-[15px]">
                    <ProviderIcon kind={kind} />
                    {name}
                  </li>
                ))}
              </ul>
            </li>
            {POINTS.map(([title, text]) => (
              <li key={title} className="py-4 text-[17px] leading-snug">
                <span className="font-semibold">{title}</span>
                {text && <span className="text-(--site-muted)"> {text}</span>}
              </li>
            ))}
          </ul>
        </div>

        <div className="flex flex-col justify-center lg:col-span-6">
          <CodeBlock className="rounded-2xl border-(--site-line) bg-(--site-sunken) font-sans shadow-[0_24px_48px_-32px_rgb(14_14_20/0.3)] dark:bg-(--site-sunken)">
            <CodeBlockHeader className="px-5 pt-4">
              <CodeBlockTitle className="text-[15px]">On your server</CodeBlockTitle>
              <CodeBlockActions>
                <CodeBlockCopyButton value={DOCKER} aria-label="Copy the commands" className="tap-target" />
              </CodeBlockActions>
            </CodeBlockHeader>
            <CodeBlockContent wrap className="px-5 py-4 text-[13px] leading-7 sm:text-[14px]">
              {DOCKER}
            </CodeBlockContent>
            <CodeBlockFooter className="border-t border-(--site-line) px-5 pt-3 pb-4 text-[14px]">
              Postgres, the API and the web app, started together.
            </CodeBlockFooter>
          </CodeBlock>
          <div className="mt-6 flex flex-col gap-3 sm:flex-row">
            <Button asChild className={CTA.onGround.primary}>
              <a href={LINKS.selfHosting}>Read the self-hosting guide</a>
            </Button>
            <Button asChild variant="outline" className={CTA.onGround.secondary}>
              <a href={LINKS.github}>
                <GithubMark className="size-[18px]" /> View on GitHub
              </a>
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}
