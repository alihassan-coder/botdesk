/*
 * The landing page's one button pair, on top of shadcn's Button: pills in Outfit, a size up
 * from the app's, pressed to 0.96. `onField` is for the Ultramarine fields, `onGround` for the page.
 */
const BASE =
  "site-press h-12 rounded-full px-6 text-base font-semibold active:not-aria-[haspopup]:translate-y-0 [&_svg:not([class*='size-'])]:size-[18px]";

export const CTA = {
  onField: {
    primary: `${BASE} bg-white text-(--site-field) hover:bg-white/90`,
    secondary: `${BASE} border-white/45 bg-transparent text-white hover:bg-white/10 hover:text-white dark:border-white/35 dark:bg-transparent dark:hover:bg-white/10`,
  },
  onGround: {
    primary: `${BASE} bg-(--site-accent) text-(--site-accent-ink) hover:bg-(--site-accent)/90`,
    secondary: `${BASE} border-(--site-line) bg-transparent text-(--site-ink) hover:bg-(--site-sunken) hover:text-(--site-ink) dark:border-(--site-line) dark:bg-transparent dark:hover:bg-(--site-sunken)`,
  },
} as const;
