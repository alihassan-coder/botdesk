import type { ToolCallPart } from "@/data/types";
import { toolTitle } from "./approval-text";

/**
 * What a bot did, the way a person would say it: "Searched the inbox for “invoices”", not
 * "Used gmail.search · done". One place for every tool we know; any other (an MCP server's, a new
 * plugin's) falls back to its own name. Pure, so each sentence is easy to test.
 */

interface Words {
  /** "Searching the inbox", while it runs. */
  doing: string;
  /** "Searched the inbox", once done. */
  did: string;
  /** "search the inbox", after "Couldn't" and "Wasn't allowed to". */
  base: string;
  /** Several in a row: "Read 4 emails". */
  many?: (n: number) => string;
  /** What this call was about, from its arguments: " for “invoices”". Replaces nothing when it isn't known. */
  about?: (args: Record<string, unknown>) => string;
  /** The words when `about` found something and they'd read better without the general ones ("Read" + " plan.md"). */
  short?: Pick<Words, "doing" | "did" | "base">;
}

const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");
const quoted = (value: unknown) => (text(value) ? ` for “${clip(text(value))}”` : "");
const clip = (value: string) => (value.length > 60 ? `${value.slice(0, 59).trimEnd()}…` : value);
/** " plan.md": the file's name, without its folders. */
const fileAt = (args: Record<string, unknown>) => (text(args.path) ? ` ${clip(text(args.path).split("/").at(-1) ?? "")}` : "");
const forQuery = (args: Record<string, unknown>) => quoted(args.query);

/** " example.com": the site, which says more than a long address. */
function siteAt(args: Record<string, unknown>): string {
  try {
    return ` ${new URL(text(args.url)).hostname.replace(/^www\./, "")}`;
  } catch {
    return "";
  }
}

const words = (doing: string, did: string, base: string, more: Partial<Words> = {}): Words => ({ doing, did, base, ...more });

const webSearch = words("Searching the web", "Searched the web", "search the web", { about: forQuery, many: (n) => `Searched the web ${n} times` });
const command = words("Running a command", "Ran a command", "run a command", { many: (n) => `Ran ${n} commands` });
const readPage = { doing: "Reading", did: "Read", base: "read" };

const TOOLS: Record<string, Words> = {
  "web.search": webSearch,
  "brave-search.search": webSearch,
  "web.helpers": words("Sending out helpers", "Sent out helpers", "send out helpers"),
  "web.read": words("Reading a web page", "Read a web page", "read a web page", { about: siteAt, short: readPage, many: (n) => `Read ${n} web pages` }),

  "gmail.search": words("Searching the inbox", "Searched the inbox", "search the inbox", { about: forQuery, many: (n) => `Searched the inbox ${n} times` }),
  "gmail.read_thread": words("Reading an email", "Read an email", "read an email", { many: (n) => `Read ${n} emails` }),
  "gmail.read_attachment": words("Reading an attachment", "Read an attachment", "read an attachment", { many: (n) => `Read ${n} attachments` }),
  "gmail.list_labels": words("Checking the inbox's labels", "Checked the inbox's labels", "check the inbox's labels"),
  "gmail.add_labels": words("Labelling an email", "Labelled an email", "label an email", { many: (n) => `Labelled ${n} emails` }),
  "gmail.remove_labels": words("Taking a label off an email", "Took a label off an email", "take a label off an email", { many: (n) => `Took labels off ${n} emails` }),
  "gmail.archive": words("Archiving an email", "Archived an email", "archive an email", { many: (n) => `Archived ${n} emails` }),
  "gmail.list_drafts": words("Looking through the drafts", "Looked through the drafts", "look through the drafts"),
  "gmail.create_draft": words("Writing a draft", "Wrote a draft", "write a draft", { many: (n) => `Wrote ${n} drafts` }),
  "gmail.send_draft": words("Sending a draft", "Sent a draft", "send a draft", { many: (n) => `Sent ${n} drafts` }),
  "gmail.send": words("Sending an email", "Sent an email", "send an email", { many: (n) => `Sent ${n} emails` }),
  "gmail.trash": words("Moving an email to the trash", "Moved an email to the trash", "move an email to the trash", { many: (n) => `Moved ${n} emails to the trash` }),

  "browser.open": words("Opening a page", "Opened a page", "open a page", { about: siteAt, short: { doing: "Opening", did: "Opened", base: "open" }, many: (n) => `Opened ${n} pages` }),
  "browser.search": words("Searching on the page", "Searched on the page", "search on the page", { many: (n) => `Searched ${n} times on the page` }),
  "browser.read": words("Reading the page", "Read the page", "read the page", { many: (n) => `Read ${n} pages` }),
  "browser.follow": words("Following a link", "Followed a link", "follow a link", { many: (n) => `Followed ${n} links` }),
  "browser.click": words("Clicking on the page", "Clicked on the page", "click on the page", { many: (n) => `Clicked ${n} times on the page` }),
  "browser.type": words("Filling in the page", "Filled in the page", "fill in the page"),
  "browser.choose": words("Picking an option on the page", "Picked an option on the page", "pick an option on the page"),
  "browser.back": words("Going back a page", "Went back a page", "go back a page"),
  "browser.screenshot": words("Taking a picture of the page", "Took a picture of the page", "take a picture of the page"),
  "browser.download": words("Downloading a file", "Downloaded a file", "download a file", { many: (n) => `Downloaded ${n} files` }),

  "computer.run": command,
  "computer.inspect": command,
  "computer.start_app": words("Starting an app on its computer", "Started an app on its computer", "start an app on its computer"),
  "computer.stop_app": words("Stopping an app on its computer", "Stopped an app on its computer", "stop an app on its computer"),
  "computer.app_logs": words("Checking an app's log", "Checked an app's log", "check an app's log"),
  "computer.preview": words("Opening a preview", "Opened a preview", "open a preview"),
  "computer.open": words("Opening something on its screen", "Opened something on its screen", "open something on its screen"),
  "computer.screenshot": words("Looking at its screen", "Looked at its screen", "look at its screen", { many: (n) => `Looked at its screen ${n} times` }),
  "computer.upload": words("Copying a file to its computer", "Copied a file to its computer", "copy a file to its computer"),
  "computer.download": words("Saving a file from its computer", "Saved a file from its computer", "save a file from its computer"),

  "files.list": words("Looking through its files", "Looked through its files", "look through its files"),
  "files.read": words("Reading a file", "Read a file", "read a file", { about: fileAt, short: readPage, many: (n) => `Read ${n} files` }),
  "files.search": words("Searching its files", "Searched its files", "search its files", { many: (n) => `Searched its files ${n} times` }),
  "files.edit": words("Changing a file", "Changed a file", "change a file", { about: fileAt, short: { doing: "Changing", did: "Changed", base: "change" }, many: (n) => `Changed ${n} files` }),
  "files.save": words("Saving a file", "Saved a file", "save a file", { about: fileAt, short: { doing: "Saving", did: "Saved", base: "save" }, many: (n) => `Saved ${n} files` }),
  "files.send": words("Sending a file from the computer", "Sent a file from the computer", "send a file from the computer", { about: fileAt, short: { doing: "Sending", did: "Sent", base: "send" }, many: (n) => `Sent ${n} files from the computer` }),
  "files.fetch": words("Getting a file onto the computer", "Got a file onto the computer", "get a file onto the computer", { about: fileAt, short: { doing: "Getting", did: "Got", base: "get" }, many: (n) => `Got ${n} files onto the computer` }),
  "files.delete": words("Deleting a file", "Deleted a file", "delete a file", { about: fileAt, short: { doing: "Deleting", did: "Deleted", base: "delete" }, many: (n) => `Deleted ${n} files` }),

  "workshop.write": words("Making a file", "Made a file", "make a file", { about: fileAt, short: { doing: "Making", did: "Made", base: "make" }, many: (n) => `Made ${n} files` }),
  "workshop.run": words("Working it out with code", "Worked it out with code", "work it out with code", { many: (n) => `Worked it out with code, ${n} times` }),
  "workshop.run_at_anthropic": words("Working it out with code at Anthropic", "Worked it out with code at Anthropic", "work it out with code at Anthropic"),
  "workshop.run_at_openai": words("Working it out with code at OpenAI", "Worked it out with code at OpenAI", "work it out with code at OpenAI"),

  "platform.list_bots": words("Looking at your bots", "Looked at your bots", "look at your bots"),
  "platform.get_bot": words("Looking at a bot's settings", "Looked at a bot's settings", "look at a bot's settings"),
  "platform.list_approvals": words("Checking what's waiting for approval", "Checked what's waiting for approval", "check what's waiting for approval"),
  "platform.usage": words("Checking what was spent", "Checked what was spent", "check what was spent"),
  "platform.create_bot": words("Creating a bot", "Created a bot", "create a bot"),
  "platform.edit_bot": words("Changing a bot", "Changed a bot", "change a bot"),
  "platform.create_routine": words("Creating a routine", "Created a routine", "create a routine"),
};

/** An app connected by its API (ADR 0060): always these four tools, said with the app's name. */
const OWN_API_TOOL = /^(api-[^.]+)\.(look_up|read|change|delete)$/;
const OWN_API: Record<string, (app: string) => Words> = {
  look_up: (app) => words(`Looking up how ${app} works`, `Looked up how ${app} works`, `look up how ${app} works`),
  read: (app) => words(`Reading from ${app}`, `Read from ${app}`, `read from ${app}`, { many: (n) => `Read from ${app} ${n} times` }),
  change: (app) => words(`Changing something in ${app}`, `Changed something in ${app}`, `change something in ${app}`, { many: (n) => `Made ${n} changes in ${app}` }),
  delete: (app) => words(`Deleting something in ${app}`, `Deleted something in ${app}`, `delete something in ${app}`, { many: (n) => `Deleted ${n} things in ${app}` }),
};
export const ownApiOf = (tool: string): string | undefined => OWN_API_TOOL.exec(tool)?.[1];

/** Names of the apps connected by their API, by plugin id. One we don't know (removed since) is "an app". */
export type AppNames = Record<string, string>;

function wordsFor(tool: string, apps: AppNames): Words | undefined {
  const [, plugin, name] = OWN_API_TOOL.exec(tool) ?? [];
  return name ? OWN_API[name](apps[plugin] ?? "an app") : TOOLS[tool];
}

/** Tools that only look, or work in the bot's own files and computer. Every other one changes something people care about. */
const INSIDE = new Set([
  "web.search", "web.read", "web.helpers", "brave-search.search",
  "gmail.search", "gmail.read_thread", "gmail.read_attachment", "gmail.list_labels", "gmail.list_drafts",
  "browser.open", "browser.read", "browser.follow", "browser.search", "browser.back", "browser.screenshot", "browser.download",
  "computer.run", "computer.inspect", "computer.start_app", "computer.stop_app", "computer.app_logs", "computer.preview", "computer.open",
  "computer.screenshot", "computer.upload", "computer.download",
  "files.list", "files.read", "files.search", "files.edit", "files.save", "files.send", "files.fetch",
  "workshop.write", "workshop.run",
  "platform.list_bots", "platform.get_bot", "platform.list_approvals", "platform.usage",
]);
export const staysInside = (tool: string) => INSIDE.has(tool) || (ownApiOf(tool) !== undefined && /\.(look_up|read)$/.test(tool));

/** Small changes that come in long rows (labels, clicks) can share a line, which names them first. */
const SMALL = new Set(["gmail.add_labels", "gmail.remove_labels", "gmail.archive", "gmail.create_draft", "browser.click", "browser.type", "browser.choose"]);

/**
 * A step nobody should have to open a line to find out about: it sent, deleted or changed something, or it's a
 * tool we don't know. Not one that didn't happen, and not a local agent's (its own words say what each step was).
 */
export function standsOut({ tool, status }: Pick<ToolCallPart, "tool" | "status">): boolean {
  if (status === "failed" || status === "denied") return false;
  return status === "unknown" || !(staysInside(tool) || SMALL.has(tool) || tool.startsWith("local."));
}

/** The words for one call, with what it was about when we know. */
function sentence({ tool, args = {} }: Pick<ToolCallPart, "tool" | "args">, apps: AppNames): Pick<Words, "doing" | "did" | "base"> {
  // A local agent describes its own steps ("Edit src/app.ts"), so its words are used as they are.
  if (tool.startsWith("local.") && text(args.title)) {
    const title = clip(text(args.title));
    return { doing: title, did: title, base: `do this: ${title}` };
  }
  const known = wordsFor(tool, apps);
  if (!known) {
    const name = `${toolTitle(tool)}${forQuery(args)}`;
    return { doing: `Using ${name}`, did: `Used ${name}`, base: `use ${name}` };
  }
  const about = known.about?.(args) ?? "";
  const { doing, did, base } = about && known.short ? known.short : known;
  return { doing: doing + about, did: did + about, base: base + about };
}

/** One step, as it stands: "Searching…", "Searched…", "Couldn't search…". */
export function stepWords(part: Pick<ToolCallPart, "tool" | "args" | "status">, apps: AppNames = {}): string {
  const { doing, did, base } = sentence(part, apps);
  switch (part.status) {
    case "running": return doing;
    case "succeeded": return did;
    case "failed": return `Couldn't ${base}`;
    case "denied": return `Wasn't allowed to ${base}`;
    case "unknown": return `Tried to ${base}. It may have been done`;
  }
}

/**
 * Several finished steps as one line, about the ones that worked: "Ran 12 commands", or "Searched the
 * inbox and 3 more steps". One that changed something is named before those that only looked. How many
 * didn't work is `failedSteps`' to say.
 */
export function stepsSummary(parts: Pick<ToolCallPart, "tool" | "args" | "status">[], apps: AppNames = {}): string {
  if (parts.length === 1) return stepWords(parts[0], apps);
  const worked = parts.filter((p) => p.status === "succeeded");
  if (worked.length === 0) {
    const failed = parts.filter((p) => p.status !== "denied").length;
    return failed > 0 ? `Tried ${things(failed)} that didn't work` : `Wasn't allowed to do ${things(parts.length)}`;
  }
  const first = worked.find((p) => !staysInside(p.tool)) ?? worked[0];
  if (worked.length === 1) return stepWords(first, apps);
  const kind = (tool: string) => TOOLS[tool] ?? tool;
  const many = worked.every((p) => kind(p.tool) === kind(first.tool)) ? wordsFor(first.tool, apps)?.many : undefined;
  const more = worked.length - 1;
  return many ? many(worked.length) : `${stepWords(first, apps)} and ${more} more ${more === 1 ? "step" : "steps"}`;
}

const things = (n: number) => (n === 1 ? "1 thing" : `${n} things`);

/** "1 didn't work, 2 weren't allowed", next to the summary of the rest. "" when the summary says it all. */
export function failedSteps(parts: Pick<ToolCallPart, "status">[]): string {
  const count = (status: ToolCallPart["status"]) => parts.filter((p) => p.status === status).length;
  const [worked, failed, denied] = [count("succeeded"), count("failed"), count("denied")];
  return [
    failed > 0 && worked > 0 ? `${failed} didn't work` : "",
    denied > 0 && worked + failed > 0 ? `${denied} ${denied === 1 ? "wasn't" : "weren't"} allowed` : "",
  ].filter(Boolean).join(", ");
}
