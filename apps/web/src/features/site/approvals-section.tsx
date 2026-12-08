import { ShieldAlert } from "lucide-react";
import { ApprovalDemo } from "./approval-demo";
import { SecurityScale } from "./security-scale";

/** Approvals: the card a bot shows before anything risky, then how much each bot may do alone. */
export function ApprovalsSection() {
  return (
    <section id="approvals" aria-labelledby="approvals-title" className="py-24 sm:py-32">
      <div className="mx-auto max-w-[1200px] px-6 sm:px-8">
        <div className="grid gap-x-12 gap-y-6 lg:grid-cols-12">
          <h2 id="approvals-title" className="site-heading lg:col-span-6">
            It asks before anything risky.
          </h2>
          <p className="site-body max-w-[58ch] text-(--site-muted) lg:col-span-6 lg:pt-2">
            Before a bot sends an email, spends money or deletes something, it stops and shows you exactly what it wants to do.
            Approve it, change it, or say no. Nothing happens until you decide.
          </p>
        </div>

        <div className="mt-14 lg:mt-20 lg:pl-[calc((100%+3rem)/12)]">
          <ApprovalDemo />
        </div>

        <div className="mt-20 border-t border-(--site-line) pt-12 sm:mt-28">
          <SecurityScale />
          <p className="mt-12 flex max-w-[68ch] gap-3 text-[16px] leading-relaxed text-(--site-muted)">
            <ShieldAlert className="mt-0.5 size-5 shrink-0 text-(--site-ink)" aria-hidden />
            <span>
              Once a bot has read an email or a web page, it asks before acting outside BotDesk, even if it could act alone before.
              Outside text can try to trick it.
            </span>
          </p>
        </div>
      </div>
    </section>
  );
}
