"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useTemplateList } from "@/data/store";
import { PageHeader } from "@/features/shell/page-header";
import { TemplateCard } from "./template-card";
import { useTemplateSurroundings } from "./use-template-surroundings";

/**
 * /marketplace — the few ready-made bots that do a real job today, each saying whether it can start right
 * now, or build your own. Hiring one opens its chat with a first message ready to send.
 */
export function MarketplaceScreen() {
  const router = useRouter();
  const { status, items: templates } = useTemplateList();
  const around = useTemplateSurroundings();
  const [hiring, setHiring] = useState<string | null>(null);

  async function hire(templateId: string, name: string) {
    setHiring(templateId); // one at a time, so a double click can't hire two
    const result = await actions.createBotFromTemplate(templateId);
    setHiring(null);
    if (!result.ok) return void toast.error(result.error);
    const { uses = [], problem } = result;
    if (problem) toast.warning(`${name} joined your team, but not everything is set up`, { description: problem });
    else toast.success(`${name} joined your team. ${uses.length > 0 ? `Uses ${uses.join(" and ")}. ` : ""}Send the first message, or write your own.`);
    router.push(`/chat/${result.threadId}`);
  }

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Marketplace" />
      <div className="@container flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-4xl flex-col gap-6 p-4 md:p-8">
          <div>
            <h2 className="text-3xl font-semibold tracking-tight">Hire a teammate</h2>
            <p className="mt-1 text-pretty text-muted-foreground">
              A few bots that each do one job well. Hire one and send it the message you see here. You can change anything about it later.
            </p>
          </div>

          <section className="grid gap-4 @2xl:grid-cols-2" aria-label="Bots you can hire">
            {status === "loading" && templates.length === 0 && [0, 1].map((i) => <Skeleton key={i} className="min-h-60 rounded-2xl" />)}
            {templates.map((t) => (
              <TemplateCard key={t.id} template={t} around={around} hiring={hiring === t.id} disabled={hiring !== null} onHire={() => hire(t.id, t.name)} />
            ))}
          </section>

          {status === "error" && templates.length === 0 && (
            <div className="flex flex-col items-center gap-2 text-center text-sm text-muted-foreground" role="alert">
              <p>The marketplace didn&apos;t load.</p>
              <Button variant="outline" size="sm" onClick={() => void actions.loadTemplates()}>Try again</Button>
            </div>
          )}

          <Link
            href="/bots/new"
            className="flex items-center gap-3 rounded-2xl border border-dashed p-5 text-muted-foreground transition-colors hover:border-foreground/40 hover:text-foreground"
          >
            <Plus className="size-5 shrink-0" aria-hidden />
            <span>
              <span className="block font-medium text-foreground">Build your own</span>
              <span className="text-sm">Name it, give it a job, set its limits.</span>
            </span>
          </Link>
        </div>
      </div>
    </div>
  );
}
