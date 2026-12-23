import { TeamDesk } from "./team-desk";

/** The team at one long desk: a group chat with people and bots in it, and a place for one of yours. */
export function TeamSection() {
  return (
    <section aria-labelledby="team-title" className="bg-(--site-sunken) py-24 sm:py-32">
      <div className="mx-auto max-w-[1200px] px-4 sm:px-8">
        <div className="grid gap-x-14 gap-y-6 max-sm:px-2 lg:grid-cols-12 lg:items-end">
          <h2 id="team-title" className="site-heading lg:col-span-6">
            People and bots in one chat.
          </h2>
          <p className="site-body max-w-[52ch] text-(--site-muted) lg:col-span-6">
            Every bot has a name and a job, and you talk to it like a colleague. Bots hand work to each other, and the people you work
            with see it all in the same chat.
          </p>
        </div>
        <TeamDesk />
      </div>
    </section>
  );
}
