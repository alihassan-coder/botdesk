"use client";

import { useEffect, useRef, useState } from "react";
import { BotCharacter, type CharacterHandle } from "@botdesk/characters";
import { MCP_CATALOGUE } from "@/lib/mcp-catalogue";
import { cn } from "@/lib/utils";
import { TEAM } from "./team";

/*
 * The apps bots can work in, as a ring of real app icons around Chief: pick one and Chief turns
 * to look at it, a wire draws out to it, and the panel says what a bot can do there. The ring is
 * read from the catalogue that "Connect apps" offers, so the page never shows an app the product
 * can't add. The icons are files in public/brands (see its README for where each comes from).
 *
 * Geometry is in % of the square hub: the icons sit on a circle of radius RING, and each wire
 * runs from just outside Chief (WIRE_FROM) to just short of its icon (WIRE_TO).
 */
const RING = 38;
const WIRE_FROM = 17;
const WIRE_TO = 31;

/** A point on the ring, rounded so the server and the browser draw exactly the same numbers. */
function onRing(index: number, radius: number) {
  const angle = ((index * 360) / MCP_CATALOGUE.length - 90) * (Math.PI / 180);
  const round = (n: number) => Math.round(n * 1000) / 1000;
  return { x: round(50 + radius * Math.cos(angle)), y: round(50 + radius * Math.sin(angle)) };
}

/** An app's icon on a white tile, the way phones show apps, so every logo keeps its own colours in both themes. */
function AppIcon({ id, className, imageClassName }: { id: string; className?: string; imageClassName?: string }) {
  return (
    <span
      className={cn(
        "grid shrink-0 place-items-center bg-white shadow-[0_0_0_1px_rgb(14_14_20/0.06),0_1px_2px_rgb(14_14_20/0.06),0_12px_24px_-14px_rgb(14_14_20/0.45)]",
        className,
      )}
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- a small static SVG; next/image has nothing to optimise */}
      <img src={`/brands/${id}.svg`} alt="" width={28} height={28} draggable={false} className={cn("object-contain", imageClassName)} />
    </span>
  );
}

export function AppsBand() {
  const [activeId, setActiveId] = useState(MCP_CATALOGUE[0].id);
  const active = MCP_CATALOGUE.find((app) => app.id === activeId) ?? MCP_CATALOGUE[0];
  const activeIndex = MCP_CATALOGUE.indexOf(active);

  const chief = useRef<CharacterHandle>(null);
  const tiles = useRef(new Map<string, HTMLButtonElement>());
  const first = useRef(true);

  // Chief always looks at the app that's picked, and nods when it changes.
  useEffect(() => {
    chief.current?.lookAt(() => {
      const rect = tiles.current.get(activeId)?.getBoundingClientRect();
      return rect ? { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 } : { x: innerWidth / 2, y: innerHeight / 2 };
    });
    if (first.current) first.current = false;
    else chief.current?.react("nod");
  }, [activeId]);

  const from = onRing(activeIndex, WIRE_FROM);
  const to = onRing(activeIndex, WIRE_TO);

  return (
    <section aria-labelledby="apps-title" className="border-b border-(--site-line) py-20 sm:py-28">
      <div className="mx-auto grid max-w-[1200px] gap-x-12 gap-y-10 px-6 sm:px-8 lg:grid-cols-12 lg:grid-rows-[auto_1fr]">
        <div className="lg:col-span-5 lg:self-end">
          <h2 id="apps-title" className="site-heading">
            Works in your apps.
          </h2>
          <p className="site-body mt-6 max-w-[44ch] text-(--site-muted)">
            Email, web search, files and a browser come built in. Add any app with an MCP server; these {MCP_CATALOGUE.length} are
            ready to connect. Pick one to see what a bot does there.
          </p>
        </div>

        {/* The hub: Chief in the middle, the apps around. */}
        <div className="relative mx-auto aspect-square w-full max-w-[520px] lg:col-span-7 lg:col-start-6 lg:row-span-2 lg:row-start-1 lg:self-center">
          <svg viewBox="0 0 100 100" aria-hidden className="absolute inset-0 size-full overflow-visible">
            <circle cx={50} cy={50} r={RING} fill="none" stroke="var(--site-line)" strokeWidth={0.25} />
            {MCP_CATALOGUE.map((app, index) => {
              const a = onRing(index, WIRE_FROM);
              const b = onRing(index, WIRE_TO);
              return <path key={app.id} d={`M${a.x} ${a.y}L${b.x} ${b.y}`} stroke="var(--site-line)" strokeWidth={0.25} strokeLinecap="round" />;
            })}
            {/* The picked app's wire draws out from Chief each time the pick changes. */}
            <g key={active.id}>
              <path d={`M${from.x} ${from.y}L${to.x} ${to.y}`} pathLength={1} className="hub-wire" />
              <circle cx={from.x} cy={from.y} r={0.9} className="scene-dot" />
              <circle cx={to.x} cy={to.y} r={0.9} className="hub-wire-end scene-dot" />
            </g>
          </svg>

          <div className="absolute top-1/2 left-1/2 w-[29%] -translate-x-1/2 -translate-y-1/2">
            <BotCharacter
              ref={chief}
              shape={TEAM.chief.shape}
              color={TEAM.chief.color}
              mood="ready"
              reacts
              className="block h-auto w-full overflow-visible"
            />
          </div>

          <ul aria-label="Apps ready to connect">
            {MCP_CATALOGUE.map((app, index) => {
              const at = onRing(index, RING);
              const picked = app.id === active.id;
              return (
                <li key={app.id} className="absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${at.x}%`, top: `${at.y}%` }}>
                  <button
                    ref={(el) => {
                      if (el) tiles.current.set(app.id, el);
                      else tiles.current.delete(app.id);
                    }}
                    type="button"
                    aria-label={app.name}
                    aria-pressed={picked}
                    onClick={() => setActiveId(app.id)}
                    onFocus={() => setActiveId(app.id)}
                    onPointerEnter={(event) => event.pointerType === "mouse" && setActiveId(app.id)}
                    className="group/app block rounded-[15px] sm:rounded-[18px]"
                  >
                    <AppIcon
                      id={app.id}
                      className={cn(
                        "size-11 rounded-[13px] transition-[scale,box-shadow] duration-200 ease-out sm:size-14 sm:rounded-[16px]",
                        "group-hover/app:scale-[1.06] motion-reduce:transition-none",
                        picked && "scale-[1.12] shadow-[0_0_0_2px_var(--site-accent),0_14px_28px_-12px_rgb(59_48_255/0.55)] group-hover/app:scale-[1.12]",
                      )}
                      imageClassName="size-6 sm:size-7"
                    />
                  </button>
                </li>
              );
            })}
          </ul>
        </div>

        {/* What a bot can do in the picked app. */}
        <div aria-live="polite" className="flex items-start gap-4 rounded-3xl bg-(--site-sunken) p-5 sm:p-6 lg:col-span-5 lg:row-start-2 lg:self-start">
          <AppIcon id={active.id} className="size-12 rounded-[14px]" imageClassName="size-7" />
          <p className="min-h-[3lh] text-[17px] leading-snug">
            <span className="block font-semibold">{active.name}</span>
            <span className="text-(--site-muted)">{active.description}</span>
          </p>
        </div>
      </div>
    </section>
  );
}
