import Link from "next/link";
import { LEGAL_LINK, LEGAL_UPDATED, LegalPage, type LegalSection } from "./legal-page";
import { LINKS } from "./links";

const SECTIONS: LegalSection[] = [
  {
    id: "scope",
    title: "What these terms cover",
    body: (
      <>
        <p>
          BotDesk is free, open-source software under the{" "}
          <a href={LINKS.license} className={LEGAL_LINK}>
            MIT license
          </a>
          . The BotDesk maintainers (&ldquo;we&rdquo;) run a copy of it at botdesk-team.vercel.app (&ldquo;the
          service&rdquo;). These terms are the rules for using the service. By creating an account or using it, you agree
          to them.
        </p>
        <p>
          If you run BotDesk on your own server, these terms don&rsquo;t apply to that server: the MIT license does,
          and you set your own rules for your users.
        </p>
      </>
    ),
  },
  {
    id: "account",
    title: "Your account",
    body: (
      <ul>
        <li>You must be at least 16 years old to use the service.</li>
        <li>Use your real email address, and keep your password to yourself. One account is for one person.</li>
        <li>You are responsible for what happens in your account, and for the members you invite to your organization.</li>
        <li>An organization&rsquo;s owners decide who joins it and how far its bots may act on their own.</li>
      </ul>
    ),
  },
  {
    id: "ai-keys",
    title: "AI providers and your keys",
    body: (
      <>
        <p>
          The service doesn&rsquo;t include an AI model. Your organization adds its own keys for the AI providers it
          chooses, or a member lets bots work through a coding agent on their own computer, such as Claude Code, on
          their own plan. You pay those providers directly for what your bots use, and their terms apply to that use.
        </p>
        <p>We never charge you for the service, and there are no paid plans.</p>
      </>
    ),
  },
  {
    id: "bots",
    title: "What bots do for you",
    body: (
      <>
        <p>
          Bots act on your instructions, with the apps your organization connects. AI makes mistakes: a bot can
          misunderstand a task or get a fact wrong. Check anything important before you rely on it.
        </p>
        <p>
          You choose each bot&rsquo;s security level and approve its risky actions. You are responsible for what your
          bots do with your approval, or within the levels you set.
        </p>
      </>
    ),
  },
  {
    id: "fair-use",
    title: "Fair use",
    body: (
      <>
        <p>Don&rsquo;t use the service, or your bots, to:</p>
        <ul>
          <li>break the law or anyone&rsquo;s rights, including copyright and privacy;</li>
          <li>send spam, or messages people didn&rsquo;t ask for, in bulk;</li>
          <li>harass, threaten, deceive or impersonate anyone;</li>
          <li>get into accounts, apps or systems you aren&rsquo;t allowed to use;</li>
          <li>attack, overload or probe the service, or get around its limits;</li>
          <li>make or share content that sexualises children or helps someone cause serious harm.</li>
        </ul>
        <p>
          Found a security problem? Please report it privately, as our{" "}
          <a href={LINKS.security} className={LEGAL_LINK}>
            security policy
          </a>{" "}
          explains, instead of testing it on the service.
        </p>
      </>
    ),
  },
  {
    id: "content",
    title: "Your content",
    body: (
      <p>
        What you and your bots put into the service (messages, files, bots&rsquo; instructions and the rest) stays
        yours. You allow us to store and process it only to run the service for you. Make sure you have the right to
        use what you put in.
      </p>
    ),
  },
  {
    id: "availability",
    title: "A free service, without guarantees",
    body: (
      <>
        <p>
          The service is free and runs on free hosting plans. It can be slow, paused or unavailable. Work that runs in
          the background, such as routines, can stop for a while, for example when a monthly hosting limit runs out.
        </p>
        <p>
          We may change the service, limit it, or end it. If we plan to end it, we&rsquo;ll try to tell you in advance
          so you can move to your own server. Keep your own copy of anything you can&rsquo;t lose.
        </p>
      </>
    ),
  },
  {
    id: "warranty",
    title: "No warranty",
    body: (
      <p>
        The service and the software are provided &ldquo;as is&rdquo;, without warranty of any kind, as the MIT
        license says. As far as the law allows, we are not liable for any loss or damage that comes from using the
        service. That includes what your bots do, lost data, and what your AI providers charge you.
      </p>
    ),
  },
  {
    id: "ending",
    title: "Ending your use",
    body: (
      <p>
        You can stop using the service at any time. To have your account or your organization deleted, email{" "}
        <a href={`mailto:${LINKS.contactEmail}`} className={LEGAL_LINK}>
          {LINKS.contactEmail}
        </a>
        . That removes its bots, chats, routines, connections and keys. We may suspend or delete an account that breaks
        these terms or puts the service or other people at risk.
      </p>
    ),
  },
  {
    id: "changes",
    title: "Changes to these terms",
    body: (
      <p>
        We may update these terms. When we do, we change the date at the top of this page. If you keep using the service
        after a change, you accept the new terms.
      </p>
    ),
  },
  {
    id: "contact",
    title: "Contact",
    body: (
      <p>
        Questions about these terms? Open an issue on{" "}
        <a href={LINKS.issues} className={LEGAL_LINK}>
          GitHub
        </a>
        , or email{" "}
        <a href={`mailto:${LINKS.contactEmail}`} className={LEGAL_LINK}>
          {LINKS.contactEmail}
        </a>
        . How we handle your data is in our{" "}
        <Link href={LINKS.privacy} className={LEGAL_LINK}>
          privacy policy
        </Link>
        .
      </p>
    ),
  },
];

/** `/terms`: the rules for using the hosted service. */
export function TermsPage() {
  return (
    <LegalPage
      title="Terms of service"
      intro="The rules for using BotDesk at botdesk-team.vercel.app, in plain words."
      updated={LEGAL_UPDATED}
      summary={[
        "BotDesk is free and open source. You bring your own AI keys and pay your AI providers directly.",
        "You decide what your bots may do, and you are responsible for what they do with your approval.",
        "Don't use the service to break the law, spam, or get into things you aren't allowed to.",
        "The service is free and comes with no guarantees: it can be slow or paused.",
      ]}
      sections={SECTIONS}
      other={{ href: LINKS.privacy, label: "privacy policy" }}
    />
  );
}
