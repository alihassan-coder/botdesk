import { createHash } from "node:crypto";
import { createServer, type IncomingMessage, type Server } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import type { AddressInfo, Socket } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { inflateSync } from "node:zlib";
import { Chrome, findBrowser } from "../../src/local-agents/browser/chrome";
import type { Holds } from "../../src/local-agents/browser/holds";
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
  /** What was asked for with something else than GET, any address that isn't a page, and each message on an open line: "POST /order a=1", "MESSAGE /line hello". */
  readonly sent: string[] = [];
  /** The open lines (WebSockets): each answers "got " and the message. */
  readonly lines = new Set<Socket>();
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
        const isScript = url.pathname.endsWith(".js");
        response.writeHead(200, { "content-type": `text/${isScript ? "javascript" : "html"}; charset=utf-8`, "cache-control": "no-store" }).end(isScript || made.startsWith("<!doctype") ? made : `<!doctype html>${made}`);
      });
    });
    this.server.on("upgrade", (request, socket: Socket) => {
      const accept = createHash("sha1").update(`${request.headers["sec-websocket-key"]}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest("base64");
      socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
      this.lines.add(socket);
      socket.on("error", () => undefined);
      socket.on("close", () => this.lines.delete(socket));
      let left = Buffer.alloc(0);
      socket.on("data", (chunk: Buffer) => {
        for (left = Buffer.concat([left, chunk]); left.length >= 6; ) {
          const [long, at] = (left[1] & 127) === 126 ? [left.readUInt16BE(2), 4] : [left[1] & 127, 2];
          if (left.length < at + 4 + long) return;
          const said = Buffer.from(left.subarray(at + 4, at + 4 + long).map((byte, index) => byte ^ left[at + (index % 4)]));
          if ((left[0] & 15) === 8) return void socket.end();
          left = left.subarray(at + 4 + long);
          this.sent.push(`MESSAGE ${request.url} ${said}`);
          const answer = Buffer.from(`got ${said}`).subarray(0, 125);
          socket.write(Buffer.concat([Buffer.from([129, answer.length]), answer]));
        }
      });
    });
    await new Promise<void>((resolve) => this.server.listen(0, "127.0.0.1", resolve));
    this.port = (this.server.address() as AddressInfo).port;
    this.folder = await mkdtemp(join(tmpdir(), "botdesk-sites-"));
    await this.opens();
  }

  /** Closes the browser as a person would, and starts it again: what sites keep in it is still there. */
  async again(): Promise<void> {
    await this.chrome.close();
    await this.opens();
  }

  /** Where the browser keeps what sites save, and what BotDesk writes beside it. */
  get profile(): string {
    return join(this.folder, "profile");
  }

  private async opens(): Promise<void> {
    const args = [`--host-resolver-rules=${["*.example.com", "*.example.org", "*.example.net", "*.cookiebot.com"].map((site) => `MAP ${site} 127.0.0.1`).join(", ")}`];
    this.chrome = await Chrome.start(program!, this.profile, { headless: true, args });
  }

  async stop(): Promise<void> {
    for (const line of this.lines) line.destroy();
    await this.chrome?.close();
    this.server?.close();
    if (this.folder) await rm(this.folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }

  /** A tab at this page, and what was asked in it. `answer` decides; by default everything may be done, and nobody was asked. */
  async visit(address: string, answer: (ask: BrowseAsk, tab: Tab, dropped?: AbortSignal) => BrowseAnswer | boolean | Promise<BrowseAnswer | boolean> = () => true, { hasScreen = false, lookup = async (): Promise<string[]> => [], holds }: { hasScreen?: boolean; lookup?: (host: string) => Promise<string[]>; holds?: Holds } = {}) {
    const tab = await Tab.open(this.chrome, { folder: this.folder, hasScreen, lookup, ...(holds ? { holds } : {}) });
    const asked: BrowseAsk[] = [];
    const ask = async (question: BrowseAsk, dropped?: AbortSignal) => {
      asked.push(question);
      const said = await answer(question, tab, dropped);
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
