import { Suspense } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { SlidersHorizontal, Sparkles, User, Users, type LucideIcon } from "lucide-react";
import { SETTINGS_PLACES, placeOf, type SettingsPlace } from "@/lib/settings-places";
import { cn } from "@/lib/utils";

const ICONS: Record<SettingsPlace["id"], LucideIcon> = { you: User, team: Users, ai: Sparkles, advanced: SlidersHorizontal };

/**
 * Settings' four places, and the pages of the open one: a column that stays in view while you scroll
 * (bigger screens), or a row of places with the pages under it (phones). It highlights the open page from
 * the URL, so it sits in <Suspense> (see ThreadList for why).
 */
export function SettingsNav() {
  return (
    <Suspense fallback={<nav className="h-16 @3xl:w-56" />}>
      <PlaceLinks />
    </Suspense>
  );
}

function PlaceLinks() {
  const pathname = usePathname();
  const open = placeOf(pathname);

  return (
    <nav aria-label="Settings sections" className="grid grid-cols-4 gap-1 @3xl:sticky @3xl:top-8 @3xl:flex @3xl:w-56 @3xl:shrink-0 @3xl:flex-col @3xl:self-start">
      {SETTINGS_PLACES.map((place) => {
        const Icon = ICONS[place.id];
        const isOpen = place === open;
        return (
          <div key={place.id} className="contents">
            <Link
              href={place.pages[0].href}
              aria-current={isOpen ? (place.pages.length === 1 ? "page" : "true") : undefined}
              className={cn(
                "flex flex-col items-center gap-1 rounded-[10px] px-1 py-2 text-center text-xs outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 @3xl:flex-row @3xl:gap-3 @3xl:px-3 @3xl:text-left @3xl:text-sm",
                isOpen ? "bg-muted" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
              )}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              <span className="min-w-0">
                <span className={cn("block", isOpen && "font-medium")}>{place.label}</span>
                <span className="hidden text-xs font-normal text-muted-foreground @3xl:block">{place.hint}</span>
              </span>
            </Link>
            {isOpen && place.pages.length > 1 && (
              <ul aria-label={place.label} className="col-span-4 row-start-2 mt-1 flex flex-wrap gap-1 @3xl:mt-0 @3xl:mb-1 @3xl:ml-5 @3xl:flex-col @3xl:border-l @3xl:pl-3">
                {place.pages.map((page) => (
                  <li key={page.href}>
                    <Link
                      href={page.href}
                      aria-current={pathname === page.href ? "page" : undefined}
                      className={cn(
                        "block rounded-[10px] px-3 py-1.5 text-sm outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
                        pathname === page.href ? "font-medium" : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {page.label}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </nav>
  );
}
