/*
 * The results of the search engines people use (ADR 0058): where a link leads there was chosen by the engine, not by
 * the page someone wants a bot to go on from. Pure.
 */

const GOOGLE = new Set(
  "com ad ae at be ca ch cl cz de dk es fi fr gr hr hu ie it lt lu lv nl no pl pt ro rs se si sk com.ar com.au com.bd com.br com.co com.eg com.hk com.mx com.my com.ng com.pe com.ph com.pk com.sa com.sg com.tr com.tw com.ua com.vn co.id co.il co.in co.jp co.ke co.kr co.ma co.nz co.th co.uk co.za".split(" "),
);
/** The engine's hosts (without "www."), and the start of the address its results have. */
const ENGINES: [RegExp, RegExp][] = [
  [/^bing\.com$/, /^\/search$/],
  [/^(?:html\.|lite\.)?duckduckgo\.com$/, /^\/(?:html\/?|lite\/?)?$/],
  [/^search\.brave\.com$/, /^\/search$/],
  [/^ecosia\.org$/, /^\/search$/],
  [/^startpage\.com$/, /^\/(?:sp\/|do\/)?(?:dsearch|search)$/],
  [/^(?:[a-z]{2}\.)?search\.yahoo\.com$/, /^\/search/],
  [/^qwant\.com$/, /^\/$/],
  [/^kagi\.com$/, /^\/search$/],
  [/^yandex\.(?:com|com\.tr|ru|kz|by)$/, /^\/search\/?$/],
  [/^baidu\.com$/, /^\/s$/],
  [/^mojeek\.com$/, /^\/search$/],
  [/^marginalia-search\.com$/, /^\/search$/],
];

/** Whether this is a page of a search engine's results. */
export function isResults(address: string): boolean {
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    return false;
  }
  if (url.protocol !== "https:" || url.port || !url.search) return false;
  const host = url.hostname.replace(/^www\./, "");
  if (host.startsWith("google.")) return GOOGLE.has(host.slice("google.".length)) && url.pathname === "/search";
  return ENGINES.some(([engine, path]) => engine.test(host) && path.test(url.pathname));
}
