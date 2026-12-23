/* `botdesk link` and `botdesk unlink`: this computer and the person's account (ADR 0052, "Linking"). */
import { createAgentAdapters } from "../local-agents/agents/registry";
import { parseLinkInput } from "../local-agents/checks";
import { detectAgents } from "../local-agents/detection";
import { createCaller, createDesktopApi, DesktopApiError, NetworkError } from "../local-agents/server-api";
import type { Link } from "../local-agents/types";
import { parseServerAddress, PUBLIC_SERVER } from "../rules";
import { LinkFile } from "./link-file";
import { askLive } from "./live";
import { EXIT, Problem } from "./problem";
import { callIt, settle, stableNode } from "./program";
import { ON_WINDOWS, stopService } from "./service";
import { start } from "./start";
import { newerVersion, toolLines } from "./words";
import { agentEnv, type World } from "./world";

export interface LinkOptions {
  code: string;
  server?: string;
  name?: string;
  /** Goes on with `botdesk start`. */
  start: boolean;
}

const LONGEST_NAME = 60;

export async function link(world: World, options: LinkOptions): Promise<number> {
  const { say, places } = world;
  if (world.env.SUDO_USER) throw new Problem(`Run this without sudo. BotDesk works for the person who runs it, with their files and their tools' sign-ins: here that's ${world.env.SUDO_USER}, not ${world.userName}.`);
  const address = parseServerAddress(options.server ?? PUBLIC_SERVER);
  if (!address.ok) throw new Problem(`--server: ${address.error}`, EXIT.usage);
  const server = address.origin;
  // Everything that can be known to fail comes before the code is used up.
  if (options.start && world.platform === "win32") throw new Problem(ON_WINDOWS);
  const links = new LinkFile(places.link);
  await checkNotLinked(world, links);
  if (!links.prepare()) throw new Problem(`BotDesk can't write in ${places.config}, where it keeps this computer's link.`);

  if (world.uid === 0) say("You're signed in as root, so your bots' commands run here as root too. An account of your own is safer.");
  const name = (options.name ?? computerName(world.computerName)).trim().slice(0, LONGEST_NAME) || "My computer";
  const made = await useCode(world, server, options.code, name);
  if (!(await links.save(made)).persisted) {
    await unlinkOnServer(world, made).catch(() => undefined);
    throw new Problem(`BotDesk couldn't save this computer's link in ${places.config}, so it isn't linked. Make a new code and try again.`);
  }
  say(`Linked. This computer is "${name}" in BotDesk.`);
  say(`Its link is in ${places.link}, a file only you can read. Unlinking the computer in BotDesk ends it.`);

  const node = stableNode(world.execPath, world.env.PATH);
  const program = settle(world.program, places, node);
  const settled = { ...world, program };

  say("Checking the tools…");
  const agents = await detectAgents(createAgentAdapters(), agentEnv(settled));
  // The page shows them at once. Not reached now, `botdesk run` tells the server again.
  await createDesktopApi({ link: made, fetch: world.fetch }).reportAgents({ appVersion: program.version, agents }).catch(() => undefined);
  say(toolLines(agents));

  if (options.start) return start(settled);
  const command = callIt(program, places, world.env.PATH);
  say(world.platform === "win32" ? ON_WINDOWS : `To let your bots work here day and night: ${command} start\nOnly while this window is open: ${command} run`);
  const newer = await newerVersion(settled, server);
  if (newer) say(newer);
  return EXIT.ok;
}

/** Linked already: said before the code is used up. A link that was ended in BotDesk doesn't count. */
async function checkNotLinked(world: World, links: LinkFile): Promise<void> {
  const link = links.read();
  if (!link) return;
  const command = callIt(world.program, world.places, world.env.PATH);
  try {
    const { name } = await createDesktopApi({ link, fetch: world.fetch }).getDesktop();
    throw new Problem(`This computer is linked already, as "${name}" on ${link.apiOrigin}. To let your bots work here: ${command} start. To link it anew, first run: ${command} unlink`);
  } catch (error) {
    if (error instanceof DesktopApiError && error.status === 401) return links.clear();
    if (error instanceof Problem) throw error;
    throw new Problem(`This computer is linked to ${link.apiOrigin} already, which doesn't answer now. To link it anew, first run: ${command} unlink`);
  }
}

async function useCode(world: World, server: string, code: string, name: string): Promise<Link> {
  const notBotDesk = new Problem(`${server} doesn't answer like a BotDesk server. Check the address after --server.`);
  try {
    const { data } = await createCaller({ origin: server, token: null, fetch: world.fetch })("POST", "/desktop/link", {
      body: { code, name, platform: world.platform === "win32" || world.platform === "darwin" ? world.platform : "linux", appVersion: world.program.version },
    });
    const { desktop, token } = (data ?? {}) as { desktop?: { id?: unknown }; token?: unknown };
    const parsed = parseLinkInput({ desktopId: desktop?.id, token, apiOrigin: server }, server);
    if (!parsed.ok) throw notBotDesk;
    return parsed.link;
  } catch (error) {
    if (error instanceof NetworkError) throw new Problem(`Couldn't reach ${server}. Check the network and run this again. If the code doesn't work any more, make a new one.`);
    if (error instanceof DesktopApiError) throw error.status === 404 || error.status === 405 ? notBotDesk : new Problem(error.message);
    throw error;
  }
}

/** "Alis-Mac-mini.local" is how the network calls it, not the person. */
function computerName(hostname: string): string {
  const name = hostname.replace(/\.(local|lan|home|localdomain)$/i, "");
  return name === "localhost" ? "" : name;
}

export async function unlink(world: World): Promise<number> {
  const { say, places } = world;
  const links = new LinkFile(places.link);
  const link = links.read();
  if (!link) {
    say("This computer isn't linked to BotDesk.");
    return EXIT.ok;
  }
  await stopService(world);
  let problem: string | null = null;
  try {
    await unlinkOnServer(world, link);
  } catch (error) {
    // 401: it was unlinked in BotDesk already.
    if (!(error instanceof DesktopApiError && error.status === 401)) {
      problem = `This computer has forgotten its link, but ${link.apiOrigin} couldn't be told: ${error instanceof Error ? error.message : "it didn't answer."} Unlink it there too, in Settings → Local agents.`;
    }
  }
  links.clear();
  if (problem) throw new Problem(problem);
  const live = await askLive(places.live);
  say("Unlinked. Your bots no longer work on this computer.");
  if (typeof live === "object") say(`The \`botdesk run\` that's still open (process ${live.pid}) ends by itself.`);
  say("The files they made are still here.");
  return EXIT.ok;
}

async function unlinkOnServer(world: World, { apiOrigin, token }: Link): Promise<void> {
  await createCaller({ origin: apiOrigin, token, fetch: world.fetch })("DELETE", "/desktop");
}
