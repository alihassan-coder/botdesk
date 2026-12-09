import { useState, type CSSProperties } from "react";
import { ChevronRight, LoaderCircle, Plus, Server } from "lucide-react";
import { RISK } from "@/features/approvals/risk";
import type { RiskClass } from "@/data/types";
import { MCP_CATALOGUE } from "@/lib/mcp-catalogue";
import { cn } from "@/lib/utils";
import { Btn, PageTitle, TopBar } from "./parts";
import type { DemoState, Dispatch } from "./use-demo";

const OFFICIAL = ["gmail", "google-calendar", "google-drive", "slack", "github", "linear", "notion", "stripe", "sentry"].map(
  (id) => MCP_CATALOGUE.find((app) => app.id === id)!,
);
const nameOf = (id: string) => MCP_CATALOGUE.find((app) => app.id === id)?.name ?? id.replace("custom:", "");

/** What a bot can do in Gmail, with each action's risk, as the app's "What bots can do" lists it. */
const GMAIL_TOOLS: [string, RiskClass][] = [
  ["Read and search email", "read"],
  ["Label and archive", "write-external"],
  ["Draft replies", "write-external"],
  ["Send email", "external-send"],
];

/**
 * Connect apps, as the app lays it out: what's connected, a custom MCP server, and the official
 * MCP servers. Connect, Disconnect and adding your own server by its link all work, on sample data.
 */
export function AppsView({ state, act }: { state: DemoState; act: Dispatch }) {
  const [busy, setBusy] = useState<string[]>([]);
  const [tools, setTools] = useState(false);
  const [adding, setAdding] = useState(false);
  const [url, setUrl] = useState("");
  const connect = (id: string) => {
    setBusy((all) => [...all, id]);
    window.setTimeout(() => {
      setBusy((all) => all.filter((each) => each !== id));
      act({ type: "connect", id, on: true });
    }, 800);
  };
  const addServer = () => {
    const host = url.trim().replace(/^https?:\/\//, "").split("/")[0];
    if (!host) return;
    act({ type: "connect", id: `custom:${host}`, on: true });
    setUrl("");
    setAdding(false);
  };
  return (
    <>
      <TopBar>
        <span className="text-[14px] font-semibold">Connect apps</span>
      </TopBar>
      <div className="tour-scroll @container min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[760px] px-5 py-6 text-[13px]">
          <PageTitle title="Connect apps" line="Give your bots access to your tools. Every action has a risk level, and risky ones wait for approval." />

          <Heading order={1}>Connected</Heading>
          <div className="space-y-2">
            {state.connected.map((id) => (
              <div key={id} className="tour-rise rounded-2xl border p-3">
                <div className="flex items-center gap-3">
                  <Tile id={id} />
                  <span className="min-w-0 flex-1 leading-snug">
                    <span className="block font-medium">{nameOf(id)}</span>
                    <span className="block text-[12px] text-muted-foreground">{id.startsWith("custom:") ? "Custom MCP server" : "ali@acme.dev"}</span>
                  </span>
                  <span className="hidden rounded-md bg-success/12 px-1.5 py-0.5 text-[11.5px] font-medium text-emerald-700 @[460px]:inline dark:text-emerald-300">Connected</span>
                  <Btn look="ghost" onClick={() => act({ type: "connect", id, on: false })}>
                    Disconnect
                  </Btn>
                </div>
                {id === "gmail" && (
                  <>
                    <button type="button" tabIndex={-1} onClick={() => setTools((open) => !open)} className="mt-2 ml-12 inline-flex cursor-pointer items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground">
                      <ChevronRight className={cn("size-3.5 transition-transform duration-200", tools && "rotate-90")} /> What bots can do ({GMAIL_TOOLS.length})
                    </button>
                    <div className={cn("grid transition-[grid-template-rows] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]", tools ? "grid-rows-[1fr]" : "grid-rows-[0fr]")}>
                      <ul className="ml-12 overflow-hidden">
                        {GMAIL_TOOLS.map(([tool, risk]) => (
                          <li key={tool} className="flex items-center justify-between pt-1.5 text-[12.5px]">
                            {tool}
                            <span className="text-[11.5px] text-muted-foreground">{RISK[risk].label}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </>
                )}
              </div>
            ))}
            {state.connected.length === 0 && <p className="text-muted-foreground">Nothing connected yet.</p>}
          </div>

          <Heading order={2}>Your own server</Heading>
          <div className="tour-rise rounded-2xl border p-3" style={{ "--i": 2 } as CSSProperties}>
            <div className="flex items-center gap-3">
              <span className="grid size-9 shrink-0 place-items-center rounded-[10px] border">
                <Server className="size-4" />
              </span>
              <span className="min-w-0 flex-1 leading-snug">
                <span className="block font-medium">Custom MCP server</span>
                <span className="block text-[12px] text-muted-foreground">Connect any remote MCP server by its link. Its tools become bot tools.</span>
              </span>
              {!adding && (
                <Btn onClick={() => setAdding(true)}>
                  <Plus /> Connect
                </Btn>
              )}
            </div>
            {adding && (
              <form className="tour-rise mt-3 flex gap-2" onSubmit={(event) => { event.preventDefault(); addServer(); }}>
                <input tabIndex={-1} value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://mcp.example.com/mcp" className="h-8 min-w-0 flex-1 rounded-lg border bg-background px-2.5 outline-none focus:border-foreground/40" />
                <Btn look="solid" type="submit" disabled={!url.trim()}>Add</Btn>
              </form>
            )}
          </div>

          <Heading order={3}>Official MCP servers</Heading>
          <div className="grid grid-cols-1 gap-2.5 @[480px]:grid-cols-2 @[720px]:grid-cols-3">
            {OFFICIAL.filter((app) => !state.connected.includes(app.id)).map((app, i) => (
              <div key={app.id} className="tour-rise flex flex-col rounded-2xl border p-3" style={{ "--i": 3 + i * 0.4 } as CSSProperties}>
                <div className="flex items-center gap-2.5">
                  <Tile id={app.id} />
                  <span className="min-w-0 flex-1 leading-snug">
                    <span className="block truncate font-medium">{app.name}</span>
                    <span className="block text-[12px] text-muted-foreground">by {app.publisher}</span>
                  </span>
                  <Btn onClick={() => connect(app.id)} disabled={busy.includes(app.id)} className="h-7 px-2 text-[12px]">
                    {busy.includes(app.id) ? <LoaderCircle className="motion-safe:animate-spin" /> : "Connect"}
                  </Btn>
                </div>
                <p className="mt-2 text-[12px] leading-snug text-muted-foreground">{app.description}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}

function Heading({ order, children }: { order: number; children: string }) {
  return (
    <div className="tour-rise mt-6 mb-2 text-[13.5px] font-semibold" style={{ "--i": order } as CSSProperties}>
      {children}
    </div>
  );
}

/** An app's logo on a white tile, as phones show apps, so it reads in both themes. */
function Tile({ id }: { id: string }) {
  if (id.startsWith("custom:")) {
    return (
      <span className="grid size-9 shrink-0 place-items-center rounded-[10px] border">
        <Server className="size-4" />
      </span>
    );
  }
  return (
    <span className="grid size-9 shrink-0 place-items-center rounded-[10px] border bg-white">
      {/* eslint-disable-next-line @next/next/no-img-element -- a small static SVG; next/image has nothing to optimise */}
      <img src={`/brands/${id}.svg`} alt="" width={20} height={20} draggable={false} className="size-5 object-contain" />
    </span>
  );
}
