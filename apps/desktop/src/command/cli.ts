/* What was typed, to what it means: one sentence and an exit code for everything that isn't right. */
import { parseArgs } from "node:util";
import { link, unlink } from "./link";
import { EXIT, Problem } from "./problem";
import { run } from "./run";
import { start, stop } from "./start";
import { status } from "./status";
import type { World } from "./world";

const HELP = `Your BotDesk bots at work on a computer of your own that's always on, on the AI plan you already have.

  botdesk link <code>   Link this computer. BotDesk shows the code in Settings → Local agents
  botdesk start         Work day and night, after sign-out and restarts too
  botdesk stop          Stop, until you start it again
  botdesk run           Work only while this window is open. Ctrl+C stops it
  botdesk status        Is it linked and connected, and which tools are ready
  botdesk unlink        End the link, here and in BotDesk

With link:
  --start               Go on with "start" at once
  --name <name>         What BotDesk calls this computer
  --server <address>    Your own BotDesk server, instead of the public one

Exit codes: 0 fine, 1 didn't work, 2 wrong use, 3 not linked, not running or not connected.`;

const OPTIONS = {
  help: { type: "boolean", short: "h" },
  version: { type: "boolean", short: "v" },
  start: { type: "boolean" },
  service: { type: "boolean" },
  name: { type: "string" },
  server: { type: "string" },
} as const;

/** Which options go with which command. `--service` is for the system, and isn't in the help. */
const TAKES: Record<string, readonly string[]> = { link: ["start", "name", "server"], run: ["service"], start: [], stop: [], status: [], unlink: [] };

export async function cli(args: string[], world: World): Promise<number> {
  try {
    return await dispatch(args, world);
  } catch (error) {
    if (error instanceof Problem) {
      world.complain(error.message);
      return error.exitCode;
    }
    world.complain(`That didn't work: ${error instanceof Error ? error.message : String(error)}`);
    return EXIT.failed;
  }
}

async function dispatch(args: string[], world: World): Promise<number> {
  const { values, positionals } = parse(args);
  const [command, ...rest] = positionals;
  if (values.version) {
    world.say(world.program.version);
    return EXIT.ok;
  }
  if (values.help || !command || command === "help") {
    world.say(HELP);
    return values.help || command ? EXIT.ok : EXIT.usage;
  }
  const takes = Object.hasOwn(TAKES, command) ? TAKES[command] : null;
  if (!takes) throw new Problem(`There's no "botdesk ${command}". See botdesk --help.`, EXIT.usage);
  const extra = Object.keys(values).find((name) => !takes.includes(name)) ?? (command === "link" ? undefined : rest[0]);
  if (extra) throw new Problem(`"botdesk ${command}" doesn't take ${extra in OPTIONS ? "--" : ""}${extra}. See botdesk --help.`, EXIT.usage);

  switch (command) {
    case "link": {
      // Typed by hand, a code may come in pieces.
      const code = rest.join("");
      if (!code) throw new Problem("botdesk link needs the code BotDesk shows in Settings → Local agents → Add a computer that's always on.", EXIT.usage);
      return link(world, { code, server: values.server, name: values.name, start: values.start === true });
    }
    case "run":
      return run(world, { service: values.service === true });
    case "start":
      return start(world);
    case "stop":
      return stop(world);
    case "status":
      return status(world);
    default:
      return unlink(world);
  }
}

function parse(args: string[]) {
  try {
    return parseArgs({ args, options: OPTIONS, allowPositionals: true });
  } catch (error) {
    // "Unknown option '--serve'. To specify a positional argument starting with a '-', …": the first sentence says it.
    const [sentence] = (error instanceof Error ? error.message : String(error)).split(". ");
    throw new Problem(`${sentence.replace(/\.$/, "")}. See botdesk --help.`, EXIT.usage);
  }
}
