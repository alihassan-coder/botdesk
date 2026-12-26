import Link from "next/link";
import { LEGAL_LINK, LEGAL_UPDATED, LegalPage, type LegalSection } from "./legal-page";
import { LINKS } from "./links";

const EMAIL = (
  <a href={`mailto:${LINKS.contactEmail}`} className={LEGAL_LINK}>
    {LINKS.contactEmail}
  </a>
);

const SECTIONS: LegalSection[] = [
  {
    id: "who",
    title: "Who we are",
    body: (
      <>
        <p>
          The BotDesk maintainers (&ldquo;we&rdquo;) run the BotDesk service at botdesk-team.vercel.app and are
          responsible for the data in it.
        </p>
        <p>
          BotDesk is open source, so anyone can run it on their own server. A server someone else runs is their
          responsibility; this policy doesn&rsquo;t cover it.
        </p>
      </>
    ),
  },
  {
    id: "collect",
    title: "What we collect",
    body: (
      <ul>
        <li>
          <strong>Your account:</strong> your name, email address, time zone and password. The password is stored only
          as a one-way hash, never as itself.
        </li>
        <li>
          <strong>Your organization&rsquo;s work:</strong> bots and their settings, chats, messages, files, routines,
          approvals, the history of what bots did, and what bots remember.
        </li>
        <li>
          <strong>Work on your own computer</strong>, if you let bots work through a coding agent there: its answers, its
          steps and the questions it asks you. Your sign-in to that agent stays on your computer.
        </li>
        <li>
          <strong>Keys and connections:</strong> your AI provider keys and the sign-ins for apps you connect, such as
          Gmail. Both are stored encrypted.
        </li>
        <li>
          <strong>Technical records:</strong> when you use the service, our hosting provider logs requests, including
          your IP address and browser, to keep the service running and secure.
        </li>
      </ul>
    ),
  },
  {
    id: "use",
    title: "How we use it",
    body: (
      <>
        <p>
          Only to run the service: to sign you in, run your bots, send the emails the service needs (confirming your
          address, resetting your password and invitations), keep it secure, and fix problems.
        </p>
        <p>We don&rsquo;t sell your data, show ads, or use your data to train AI models.</p>
      </>
    ),
  },
  {
    id: "share",
    title: "Who else handles it",
    body: (
      <>
        <p>These services handle data for us or at your organization&rsquo;s choice:</p>
        <ul>
          <li>
            <strong>Vercel</strong> hosts the website and the API.
          </li>
          <li>
            <strong>Neon</strong> hosts the database.
          </li>
          <li>
            <strong>Brevo</strong> sends our emails, so it sees your name, email address and the email.
          </li>
          <li>
            <strong>The AI providers your organization chooses</strong> receive what bots send them to do their work,
            under your organization&rsquo;s keys and the providers&rsquo; own policies.
          </li>
          <li>
            <strong>The apps you connect</strong>, such as Gmail, receive what your bots send or do there.
          </li>
          <li>
            <strong>Slack</strong>, if you write to your bots from there, keeps the messages, files and approvals of those
            conversations under your organization&rsquo;s agreement with it. We keep your Slack name and account id to know
            it&rsquo;s you, until you disconnect.
          </li>
          <li>
            <strong>Websites your bots open</strong> see our server&rsquo;s address, as from any visitor.
          </li>
        </ul>
        <p>We share data with authorities only when the law requires it.</p>
      </>
    ),
  },
  {
    id: "where",
    title: "Where it is stored",
    body: (
      <p>
        The service and its database run in Singapore. Brevo, your AI providers and the apps you connect may process
        data in other countries, such as in the European Union and the United States.
      </p>
    ),
  },
  {
    id: "cookies",
    title: "Cookies",
    body: (
      <p>
        We use one cookie, to keep you signed in. It ends when you sign out or when it expires. Your browser also keeps a
        few preferences on your device, such as light or dark mode. There are no advertising or tracking cookies, and no
        analytics.
      </p>
    ),
  },
  {
    id: "keep",
    title: "How long we keep it",
    body: (
      <ul>
        <li>We keep your data while your account and organization exist.</li>
        <li>
          An organization&rsquo;s owners can have old messages deleted automatically, in Settings &rarr; Advanced &rarr;
          Memory &amp; history.
        </li>
        <li>
          When we delete an organization for you, its bots, chats, routines, connections and keys go with it. Copies can
          stay in our database provider&rsquo;s backups for a short time, until they are overwritten.
        </li>
        <li>Our hosting provider keeps request logs for a short time.</li>
      </ul>
    ),
  },
  {
    id: "rights",
    title: "Your choices and rights",
    body: (
      <>
        <p>
          You can see and change your profile in Settings &rarr; You. To get a copy of your data, or to have your account
          or your organization deleted, email {EMAIL}. We reply within 30 days.
        </p>
        <p>
          Depending on where you live, you may have the right to see, correct, delete or move your data, and to object
          to how we use it. You can also complain to your data protection authority.
        </p>
      </>
    ),
  },
  {
    id: "security",
    title: "Keeping it safe",
    body: (
      <p>
        Every connection uses HTTPS. Passwords are hashed, and keys and app sign-ins are encrypted. Bots ask before
        risky actions, as your security levels say. No system is perfectly secure: if you find a problem, please
        report it as our{" "}
        <a href={LINKS.security} className={LEGAL_LINK}>
          security policy
        </a>{" "}
        explains.
      </p>
    ),
  },
  {
    id: "children",
    title: "Children",
    body: (
      <p>
        The service is not for anyone under 16. If we learn that a child under 16 has an account, we delete it.
      </p>
    ),
  },
  {
    id: "changes",
    title: "Changes to this policy",
    body: (
      <p>
        We may update this policy. When we do, we change the date at the top of this page. The rules for using the
        service are in our{" "}
        <Link href={LINKS.terms} className={LEGAL_LINK}>
          terms of service
        </Link>
        .
      </p>
    ),
  },
  {
    id: "contact",
    title: "Contact",
    body: (
      <p>
        Questions about your data or this policy? Email {EMAIL}, or open an issue on{" "}
        <a href={LINKS.issues} className={LEGAL_LINK}>
          GitHub
        </a>{" "}
        for anything that isn&rsquo;t private.
      </p>
    ),
  },
];

/** `/privacy`: what data the hosted service keeps, why, and who else handles it. */
export function PrivacyPage() {
  return (
    <LegalPage
      title="Privacy policy"
      intro="What data BotDesk at botdesk-team.vercel.app keeps, why, and who else handles it."
      updated={LEGAL_UPDATED}
      summary={[
        "We keep what the service needs: your account, your organization's work, and its keys and connections.",
        "Passwords are hashed. AI keys and app sign-ins are encrypted.",
        "We don't sell your data, show ads, or train AI on it.",
        "Your bots send data to the AI providers and apps your organization chooses.",
        "One cookie keeps you signed in. Nothing tracks you.",
      ]}
      sections={SECTIONS}
      other={{ href: LINKS.terms, label: "terms of service" }}
    />
  );
}
