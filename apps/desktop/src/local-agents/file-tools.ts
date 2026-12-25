/*
 * The half of `files__send` and `files__fetch` that happens on this computer (ADR 0057): reading the file the
 * agent wants to give the people in the chat, and writing the copy of one they attached.
 *
 * The agent decides by itself what to send, so what may leave is narrow: one file at a time, from the folder it
 * works in (where a link leads counts, not where it stands), never one that looks like it holds keys or passwords,
 * and never one with this computer's own token in it. What comes in never replaces anything.
 */
import { lstat, mkdir, open, readFile, realpath, writeFile } from "node:fs/promises";
import { basename, extname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { touchesToolSettings } from "./tool-settings";

export const SEND_FILE = "files__send";
export const FETCH_FILE = "files__fetch";
/** Where copies go, inside the bot's working folder. */
export const FETCHED = "from-botdesk";

const MB = 1024 * 1024;
const NAME_MAX = 120;
const MAX_COPIES = 99;
/** Files people keep keys and passwords in, by name: also their copies (`id_rsa.bak`). It errs on not sending. */
const SECRET = [
  /^\.env/i,
  /\.env$/i,
  /^env\.(?:local|dev|development|test|staging|prod|production)$/i,
  /^[._](?:npmrc|yarnrc|netrc|pypirc|pgpass|my\.cnf|htpasswd|dockercfg|boto|s3cfg)(?![a-z])/i,
  /^id_(?:rsa|dsa|ecdsa|ed25519)(?!\.pub$)/i,
  /\.(?:pem|key|p12|pfx|jks|keystore|kdbx?|ppk|ovpn|tfstate|tfvars)(?![a-z0-9])/i,
  /(?:^|[^a-z])(?:credentials?|secrets?|passwords?|passwd|service[-_]?account|adminsdk)(?![a-z])/i,
];
/** Meant to be shared: `.env.example`. */
const SAMPLE = /\.(?:example|sample|template|dist)$/i;
/** What every private key starts with, whatever its file is called. */
const PRIVATE_KEY = /-----BEGIN [A-Z ]*PRIVATE KEY-----/;
const SECRET_FOLDER = /^\.(?:ssh|aws|azure|gnupg|kube|docker)$/i;
/** Names Windows keeps for devices, whatever comes after the dot. */
const RESERVED = /^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i;

export type Outgoing = { name: string; data: Buffer } | { problem: string };

/** The file at `path`, as the agent gave it, ready to be sent; or why it isn't, in a sentence for the agent. */
export async function readForSending(folder: string, args: Record<string, unknown>, { maxBytes, token }: { maxBytes: number; token: string | null }): Promise<Outgoing> {
  const path = typeof args.path === "string" ? args.path.trim() : "";
  if (!path) return { problem: "Say which file: path is where it is, inside the folder you work in." };
  let real: string;
  let inside: string;
  try {
    real = await realpath(resolve(folder, path));
    inside = relative(await realpath(folder), real);
  } catch {
    return { problem: `There's no file at ${path} in the folder you work in.` };
  }
  if (!isInside(inside)) return { problem: "Only a file inside the folder you work in can be sent." };
  // By the name it was asked for as well: a link called `.env` may lead to a file with an ordinary name.
  const asked = relative(resolve(folder), resolve(folder, path));
  if (looksSecret(inside) || looksSecret(asked) || touchesToolSettings(inside)) return { problem: `${basename(real)} looks like a file with keys, passwords or an AI tool's settings, so BotDesk doesn't send it. Tell the person where it is instead.` };
  let data: Buffer;
  try {
    const file = await open(real, "r");
    try {
      const about = await file.stat();
      if (!about.isFile()) return { problem: "That's a folder. Send the files in it one by one, or put them in a zip first." };
      if (about.size > maxBytes) return { problem: `It's ${sizeOf(about.size)}, and a file can be at most ${sizeOf(maxBytes)}. Make it smaller, or tell the person where it is on this computer.` };
      data = await file.readFile();
    } finally {
      await file.close();
    }
  } catch {
    return { problem: `${basename(real)} couldn't be read.` };
  }
  if (data.length > maxBytes) return { problem: `It got bigger than ${sizeOf(maxBytes)} while it was read.` };
  if (PRIVATE_KEY.test(data.toString("latin1"))) return { problem: "It holds a private key, so BotDesk doesn't send it. Tell the person where it is instead." };
  if (token && data.includes(token)) return { problem: "It holds this computer's own BotDesk key, so it isn't sent." };
  return { name: nameFor(typeof args.name === "string" ? args.name : "", basename(real)), data };
}

/** Writes a copy that came from BotDesk into the working folder, next to what's there. Answers its path in that folder. */
export function keepFetched(folder: string, path: string, data: Uint8Array): Promise<string> {
  return keepCopy(folder, FETCHED, path.split("/").at(-1) ?? "", data);
}

/** The same for anything that came from outside, in the folder `into` of the working folder. */
export async function keepCopy(folder: string, into: string, called: string, data: Uint8Array): Promise<string> {
  const to = join(folder, into);
  await mkdir(to, { recursive: true });
  // A link there (an agent's, or one in a project someone cloned) would put the copy wherever it leads: out of the
  // working folder, or among an AI tool's settings. Nobody was asked about that.
  if (relative(await realpath(folder), await realpath(to)).toLowerCase() !== into) throw new Error(`${into} is a link to another folder.`);
  const name = safeName(called);
  const ending = extname(name);
  const start = name.slice(0, name.length - ending.length);
  for (let copy = 1; copy <= MAX_COPIES; copy++) {
    const as = copy === 1 ? name : `${start} (${copy})${ending}`;
    if (await isLink(join(to, as))) continue; // even one that leads nowhere yet: writing would make that file
    try {
      await writeFile(join(to, as), data, { flag: "wx" });
      return `${into}/${as}`;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
      if ((await readFile(join(to, as)).catch(() => null))?.equals(data)) return `${into}/${as}`; // fetched before
    }
  }
  throw new Error(`There are already ${MAX_COPIES} files called ${name} in ${into}.`);
}

/** "1.5 MB", "12 KB". */
export function sizeOf(bytes: number): string {
  if (bytes >= MB) return `${Number((bytes / MB).toFixed(1))} MB`;
  return bytes >= 1024 ? `${Math.round(bytes / 1024)} KB` : `${bytes} bytes`;
}

async function isLink(path: string): Promise<boolean> {
  return lstat(path).then((about) => about.isSymbolicLink(), () => false);
}

function isInside(fromFolder: string): boolean {
  return fromFolder !== "" && !isAbsolute(fromFolder) && fromFolder.split(sep)[0] !== "..";
}

function looksSecret(inside: string): boolean {
  const parts = inside.split(sep);
  const name = parts.at(-1) ?? "";
  return (!SAMPLE.test(name) && SECRET.some((pattern) => pattern.test(name))) || parts.slice(0, -1).some((part) => SECRET_FOLDER.test(part));
}

/** What the agent wants it called, with the file's own ending: people open it by that. */
function nameFor(wanted: string, own: string): string {
  const name = wanted.trim() ? safeName(wanted.trim().split(/[\\/]/).at(-1) ?? "") : safeName(own);
  const ending = extname(own);
  return ending && extname(name).toLowerCase() !== ending.toLowerCase() ? `${name}${ending}` : name;
}

/** A name every system can save a file under. */
export function safeName(name: string): string {
  // eslint-disable-next-line no-control-regex
  let safe = name.replace(/[<>:"/\\|?*\u0000-\u001f\u007f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "_").replace(/[. ]+$/, "").trimStart();
  if (safe.length > NAME_MAX) {
    const ending = extname(safe).slice(0, 20);
    safe = safe.slice(0, NAME_MAX - ending.length) + ending;
  }
  if (!safe || /^\.+$/.test(safe)) safe = "file";
  return RESERVED.test(safe) ? `_${safe}` : safe;
}
