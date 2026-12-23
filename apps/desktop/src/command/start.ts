/* `botdesk start` and `botdesk stop`: hand `botdesk run` to the system, and see that it came up. */
import { dirname } from "node:path";
import { LinkFile } from "./link-file";
import { askLive, type LiveState } from "./live";
import { EXIT, Problem } from "./problem";
import { callIt, lastingFolders, settle, stableNode } from "./program";
import { NOT_LINKED } from "./run";
import { ON_WINDOWS, serviceEnv, startService, stopService } from "./service";
import { agentEnv, type World } from "./world";

const COMES_UP_MS = 30_000;
/** Longer than the service gets to end by itself (service.ts). */
const ENDS_MS = 45_000;
const LOOK_EVERY_MS = 250;

export async function start(world: World): Promise<number> {
  const { say, places } = world;
  if (world.platform === "win32") throw new Problem(ON_WINDOWS);
  if (!new LinkFile(places.link).read()) throw new Problem(NOT_LINKED, EXIT.notWorking);
  const before = await askLive(places.live);
  if (typeof before === "object" && !before.service) throw new Problem(`BotDesk runs in a terminal already (process ${before.pid}). Stop it there with Ctrl+C, then run this again.`);

  const node = stableNode(world.execPath, world.env.PATH);
  const program = settle(world.program, places, node);
  const env = agentEnv(world);
  await env.findExecutable(["node"]); // looks up the terminal's PATH, which a service doesn't get by itself
  const folders = [...new Set([...lastingFolders(env.env.PATH), dirname(node)])];
  const { notes, logs } = await startService({ ...world, node, main: program.main, version: program.version, env: serviceEnv(world.env, folders.join(":")) });

  const up = (state: LiveState | "nobody" | "silent") => typeof state === "object" && state.service && state.pid !== (typeof before === "object" ? before.pid : null);
  if (!(await waitFor(places.live, up, COMES_UP_MS))) throw new Problem(`The system started BotDesk, but it didn't come up. What it said: ${logs}`);
  say("BotDesk works on this computer now, and starts again by itself.");
  for (const note of notes) say(note);
  say(`Set the computer to never go to sleep. To see how it's doing: ${callIt(program, places, world.env.PATH)} status`);
  return EXIT.ok;
}

export async function stop(world: World): Promise<number> {
  const { say, places } = world;
  const wasService = await stopService(world);
  const left = wasService ? ((await waitFor(places.live, (state) => state === "nobody", ENDS_MS)) ? "nobody" : await askLive(places.live)) : await askLive(places.live);
  if (typeof left === "object") {
    throw new Problem(left.service ? `The system couldn't stop BotDesk (process ${left.pid}).` : `BotDesk runs in a terminal (process ${left.pid}). Stop it there with Ctrl+C.`);
  }
  say(wasService ? "Stopped. What your bots haven't finished goes on when BotDesk runs here again." : "BotDesk wasn't running here.");
  return EXIT.ok;
}

async function waitFor(address: string, is: (state: LiveState | "nobody" | "silent") => boolean, ms: number): Promise<boolean> {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise((resolve) => setTimeout(resolve, LOOK_EVERY_MS))) {
    if (is(await askLive(address))) return true;
  }
  return false;
}
