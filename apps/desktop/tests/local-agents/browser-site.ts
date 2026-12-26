import { createServer, type IncomingMessage, type Server } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { inflateSync } from "node:zlib";
import { Chrome, findBrowser } from "../../src/local-agents/browser/chrome";
import { browse, type BrowseAnswer, type BrowseAsk } from "../../src/local-agents/browser/tools";
import { Tab } from "../../src/local-agents/browser/window";

/*
 * Websites of a test, and a real Chrome that opens them (ADR 0058). Every name under example.com, example.org and
 * example.net is this computer, as if it were out on the internet, and so is a firm that keeps what was chosen in cookie
 * notices; `inside` is the person's own network.
 */

/** `null`: the site hangs up without an answer. */
type Page = string | ((url: URL, request: IncomingMessage) => string | { redirect: string } | null);
export const program = findBrowser();

export class Sites {
  /** What was asked for with something else than GET, and any address that isn't a page: "POST /order a=1". */
  readonly sent: string[] = [];
  private server!: Server;
  private folder!: string;
  chrome!: Chrome;
  port = 0;

  constructor(private readonly pages: Record<string, Page>) {}

  at = (host: string, path = "/") => `http://${host}:${this.port}${path}`;
  get inside(): string {
    return `http://127.0.0.1:${this.port}`;
  }

  async start(): Promise<void> {
    this.server = createServer((request, response) => {
      const chunks: Buffer[] = [];
      request.on("data", (chunk: Buffer) => chunks.push(chunk));
      request.on("end", () => {
        const url = new URL(request.url ?? "/", `http://${request.headers.host}`);
        const page = this.pages[url.pathname];
        if (url.pathname !== "/favicon.ico" && (request.method !== "GET" || page === undefined)) this.sent.push(`${request.method} ${request.url} ${Buffer.concat(chunks)}`.trim());
        const made = typeof page === "function" ? page(url, request) : (page ?? "<!doctype html><title>Done</title><p>Done</p>");
        if (made === null) return void request.socket.destroy();
        if (typeof made !== "string") return void response.writeHead(302, { location: made.redirect }).end();
        response.writeHead(200, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" }).end(made.startsWith("<!doctype") ? made : `<!doctype html>${made}`);
      });
    });
    await new Promise<void>((resolve) => this.server.listen(0, "127.0.0.1", resolve));
    this.port = (this.server.address() as AddressInfo).port;
    this.folder = await mkdtemp(join(tmpdir(), "botdesk-sites-"));
    const args = [`--host-resolver-rules=${["*.example.com", "*.example.org", "*.example.net", "*.cookiebot.com"].map((site) => `MAP ${site} 127.0.0.1`).join(", ")}`];
    this.chrome = await Chrome.start(program!, join(this.folder, "profile"), { headless: true, args });
  }

  async stop(): Promise<void> {
    await this.chrome?.close();
    this.server?.close();
    if (this.folder) await rm(this.folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }

  /** A tab at this page, and what was asked in it. `answer` decides; by default everything may be done, and nobody was asked. */
  async visit(address: string, answer: (ask: BrowseAsk, tab: Tab) => BrowseAnswer | boolean | Promise<BrowseAnswer | boolean> = () => true, { hasScreen = false, lookup = async (): Promise<string[]> => [] }: { hasScreen?: boolean; lookup?: (host: string) => Promise<string[]> } = {}) {
    const tab = await Tab.open(this.chrome, { folder: this.folder, hasScreen, lookup });
    const asked: BrowseAsk[] = [];
    const ask = async (question: BrowseAsk) => {
      asked.push(question);
      const said = await answer(question, tab);
      return typeof said === "boolean" ? { allowed: said } : said;
    };
    const call = (name: string, args: Record<string, unknown> = {}) => browse(tab, ask, `browser__${name}`, args);
    const first = await call("open", { url: address });
    asked.length = 0;
    /** The numbers of all that reads like this on the page now, from the top. */
    const refs = async (words: string) => [...(await call("read")).text.matchAll(new RegExp(`\\[(\\d+)\\] [^\\n]*?"${words}"`, "g"))].map((match) => Number(match[1]));
    /** Uses the element that reads like this (the first, or the one `at` this place), as a bot that has just read the page. */
    const use = async (name: string, words: string, { at = 0, ...args }: Record<string, unknown> & { at?: number } = {}) => {
      const answered = await call(name, { ref: (await refs(words))[at], [name === "click" ? "what" : "field"]: words, ...args });
      return answered;
    };
    /** What was asked, but for reading and pressing. */
    const questions = () => asked.filter(({ kind }) => kind !== "read");
    /** What the last card said would be sent, a line for each field, after the address: "POST /order", "total: 51.25". */
    const card = () => (asked.findLast(({ kind }) => kind === "send")?.sends ?? []).flatMap(({ method, address, fields, unread }) => [`${method} ${new URL(address).pathname}`, ...fields.map(({ label, value, covered }) => `${label}: ${covered ? `(${covered})` : value}`), ...(unread ? [unread] : [])]);
    return { tab, first, call, refs, use, asked, questions, card, close: () => tab.close() };
  }
}

/** The colours of a card's picture. It's one BotDesk drew on: each row is written as it is, or as what's added to the one above. */
export function coloursOf(png: Buffer): { width: number; height: number; at: (x: number, y: number) => number[] } {
  const [width, height, each] = [png.readUInt32BE(16), png.readUInt32BE(20), png[25] === 6 ? 4 : 3];
  const at = png.indexOf("IDAT") + 4;
  const rows = inflateSync(png.subarray(at, at + png.readUInt32BE(at - 8)));
  const long = width * each + 1;
  for (let y = 1; y < height; y++) if (rows[y * long] === 2) for (let x = 1; x < long; x++) rows[y * long + x] += rows[(y - 1) * long + x];
  return { width, height, at: (x, y) => [...rows.subarray(y * long + 1 + x * each, y * long + 4 + x * each)] };
}

export const settle = (ms = 600) => new Promise((resolve) => setTimeout(resolve, ms));
