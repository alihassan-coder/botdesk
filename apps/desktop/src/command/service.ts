/*
 * `botdesk start` and `botdesk stop`: the system keeps `botdesk run` going. On Linux that's a systemd
 * user service, which lasts after sign-out and starts with the computer once the person "lingers"; on
 * macOS a launch agent, which works while the person is signed in. On Windows the desktop app does this.
 */
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import type { Places } from "./places";
import { Problem } from "./problem";

/** Runs a program of the system to its end. `code` is null when it isn't there. */
export type RunTool = (command: string, args: string[]) => Promise<{ code: number | null; stdout: string; stderr: string }>;

export interface ServiceOptions {
  platform: NodeJS.Platform;
  places: Places;
  run: RunTool;
  uid: number;
  userName: string;
  /** What it starts: `node`, the program, and the environment it gets. */
  node: string;
  main: string;
  version: string;
  home: string;
  env: Record<string, string>;
}

export interface Started {
  /** What the person still has to know or do. */
  notes: string[];
  /** Where to look when it doesn't come up. */
  logs: string;
}

export const UNIT = "botdesk.service";
export const AGENT = "dev.botdesk.command";
/** An older bootstrap may still be ending: tried again this many times, this far apart. */
const BOOTSTRAP_TRIES = 20;
const BOOTSTRAP_PAUSE_MS = 500;

export const ON_WINDOWS = "On Windows the BotDesk desktop app does this: it starts when you sign in and stays in the tray. Get it at https://botdesk-team.vercel.app/downloads, or keep `botdesk run` open in a window.";

export async function startService(options: ServiceOptions): Promise<Started> {
  if (options.platform === "darwin") return startLaunchAgent(options);
  if (options.platform === "linux") return startSystemd(options);
  throw new Problem(ON_WINDOWS);
}

/** Ends it, and keeps it from starting again. False when there was none. */
export async function stopService({ platform, places, run, uid }: Pick<ServiceOptions, "platform" | "places" | "run" | "uid">): Promise<boolean> {
  if (platform === "darwin") {
    const { code } = await run("launchctl", ["bootout", `gui/${uid}/${AGENT}`]);
    rmSync(places.launchAgent, { force: true });
    return code === 0;
  }
  if (platform === "linux") {
    const { code } = await run("systemctl", ["--user", "disable", "--now", UNIT]);
    if (code !== 0) return false;
    rmSync(places.systemdUnit, { force: true });
    await run("systemctl", ["--user", "daemon-reload"]);
    return true;
  }
  return false;
}

/* ---------- Linux ---------- */

async function startSystemd({ places, run, userName, ...unit }: ServiceOptions): Promise<Started> {
  const reached = await run("systemctl", ["--user", "show", "--property=Version"]);
  if (reached.code === null) throw new Problem("This Linux has no systemd, which `botdesk start` needs. Keep `botdesk run` going with what your system uses instead.");
  if (reached.code !== 0) throw new Problem(`systemd doesn't answer for ${userName}. Sign in as ${userName} itself, not with su or sudo, and try again. Or keep \`botdesk run\` going another way.`);

  write(places.systemdUnit, systemdUnit(unit));
  for (const args of [["daemon-reload"], ["enable", UNIT], ["restart", UNIT]]) {
    const { code, stderr } = await run("systemctl", ["--user", ...args]);
    if (code !== 0) throw new Problem(`systemd couldn't ${args[0]} BotDesk's service: ${sentence(stderr)}`);
  }
  return { notes: await linger(run, userName), logs: `journalctl --user -u ${UNIT} -n 50` };
}

/** A user's services end when they sign out, and start when they sign in, unless they linger. */
async function linger(run: RunTool, userName: string): Promise<string[]> {
  const lingers = async () => (await run("loginctl", ["show-user", userName, "--property=Linger"])).stdout.trim() === "Linger=yes";
  if (await lingers()) return [];
  await run("loginctl", ["enable-linger"]);
  if (await lingers()) return [`Linux now keeps your services running while you're signed out, and starts them with the computer (lingering). To undo that: loginctl disable-linger ${userName}`];
  return [`One more step, once: sudo loginctl enable-linger ${userName}\nWithout it, Linux stops your bots here when you sign out, and starts them only when you sign in.`];
}

export function systemdUnit({ node, main, version, home, env }: Pick<ServiceOptions, "node" | "main" | "version" | "home" | "env">): string {
  return [
    `# Made by \`botdesk start\` (${version}), which writes it anew each time. \`botdesk stop\` removes it.`,
    "[Unit]",
    "Description=BotDesk: your bots work on this computer",
    "Documentation=https://github.com/alihassan-coder/botdesk",
    // Never gives up: a computer that's always on may be without its network for a night.
    "StartLimitIntervalSec=0",
    "",
    "[Service]",
    `ExecStart=${[node, main].map((text) => systemdQuote(text, true)).join(" ")} run --service`,
    `WorkingDirectory=${systemdPath(home)}`,
    ...Object.entries(env).map(([name, value]) => `Environment=${systemdQuote(`${name}=${value}`)}`),
    "Restart=on-failure",
    "RestartSec=10",
    // The program ends the tools it started itself; whatever is left after that is killed.
    "KillMode=mixed",
    "TimeoutStopSec=40",
    // One tool that takes too much memory doesn't end the rest.
    "OOMPolicy=continue",
    "",
    "[Install]",
    "WantedBy=default.target",
    "",
  ].join("\n");
}

/** One word of a unit file: in quotes, with what systemd would read as an escape or a placeholder doubled. */
function systemdQuote(text: string, command = false): string {
  const escaped = plain(text).replaceAll("\\", "\\\\").replaceAll('"', '\\"').replaceAll("%", "%%");
  return `"${command ? escaped.replaceAll("$", "$$$$") : escaped}"`;
}

/** A path that systemd takes as it is, spaces too; only its placeholders are doubled. */
function systemdPath(text: string): string {
  return plain(text).replaceAll("%", "%%");
}

/* ---------- macOS ---------- */

async function startLaunchAgent({ places, run, uid, ...agent }: ServiceOptions): Promise<Started> {
  mkdirSync(dirname(places.log), { recursive: true });
  write(places.launchAgent, launchAgent({ ...agent, log: places.log }));
  await run("launchctl", ["bootout", `gui/${uid}/${AGENT}`]);
  await run("launchctl", ["enable", `gui/${uid}/${AGENT}`]);
  for (let attempt = 1; ; attempt++) {
    const { code, stderr } = await run("launchctl", ["bootstrap", `gui/${uid}`, places.launchAgent]);
    if (code === 0) break;
    if (attempt < BOOTSTRAP_TRIES && !/Domain does not support/i.test(stderr)) {
      await new Promise((resolve) => setTimeout(resolve, BOOTSTRAP_PAUSE_MS));
      continue;
    }
    rmSync(places.launchAgent, { force: true });
    if (/Domain does not support|error: 125/i.test(stderr)) throw new Problem("macOS starts this only for someone who's signed in on the Mac itself. Sign in on its screen, then run `botdesk start` again, there or from here.");
    throw new Problem(`macOS couldn't start BotDesk: ${sentence(stderr)}`);
  }
  return {
    notes: ["macOS starts it when you sign in, and stops it when you sign out. On a Mac nobody signs in to, turn on automatic login (System Settings → Users & Groups)."],
    logs: `tail -n 50 ${places.log}`,
  };
}

export function launchAgent({ node, main, home, env, log }: Pick<ServiceOptions, "node" | "main" | "home" | "env"> & { log: string }): string {
  const text = (value: string) => `<string>${plain(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")}</string>`;
  return `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- Made by botdesk start, which writes it anew each time. botdesk stop removes it. -->
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${AGENT}</string>
  <key>ProgramArguments</key>
  <array>
    ${[node, main, "run", "--service"].map(text).join("\n    ")}
  </array>
  <key>WorkingDirectory</key>
  ${text(home)}
  <key>EnvironmentVariables</key>
  <dict>
    ${Object.entries(env).map(([name, value]) => `<key>${name}</key>\n    ${text(value)}`).join("\n    ")}
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ExitTimeOut</key>
  <integer>40</integer>
  <key>StandardOutPath</key>
  ${text(log)}
  <key>StandardErrorPath</key>
  ${text(log)}
</dict>
</plist>
`;
}

/* ---------- Both ---------- */

/** Nobody else needs to read these: a proxy's address may hold a password. */
function write(file: string, text: string): void {
  mkdirSync(dirname(file), { recursive: true });
  rmSync(file, { force: true });
  writeFileSync(file, text, { mode: 0o600 });
}

/** A path or a value with a line break in it could add lines of its own to these files. */
function plain(text: string): string {
  if (/[\u0000-\u001f\u007f]/.test(text)) throw new Problem("A folder or setting on this computer has a line break in its name, which can't go into a service file.");
  return text;
}

function sentence(stderr: string): string {
  const line = stderr.split("\n").map((each) => each.trim()).find(Boolean) ?? "it didn't say why.";
  return line.length > 300 ? `${line.slice(0, 299)}…` : line;
}

const PASSED_ON = [
  // Where the tools keep their sign-ins and settings, when that isn't the usual place.
  "CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "SHELL",
  // How this network is reached: a proxy, or a company's or your own certificates.
  "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "NODE_USE_ENV_PROXY", "NODE_EXTRA_CA_CERTS",
];

/** The environment a service gets: the PATH the tools were found on, and the few settings above. Never a key. */
export function serviceEnv(env: Record<string, string | undefined>, path: string): Record<string, string> {
  return { PATH: path, ...Object.fromEntries(PASSED_ON.flatMap((name) => (env[name] ? [[name, env[name]]] : []))) };
}
