/*
 * The program itself: its version, the `node` that runs it, and a copy of its own. `npx` runs programs
 * from a cache that npm may empty, so a computer that's linked through npx gets a copy in the person's
 * own folder, and a `botdesk` to start it with. Installed any other way, it stays where it is.
 */
import { chmodSync, cpSync, existsSync, mkdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { delimiter, dirname, isAbsolute, join, sep } from "node:path";
import type { Places } from "./places";

export interface Program {
  version: string;
  /** The folder with its package.json, README, licence and dist/. */
  root: string;
  main: string;
  /** Runs from npx's cache. */
  fromNpx: boolean;
}

export function programAt(root: string): Program {
  const { version } = JSON.parse(readFileSync(join(root, "package.json"), "utf8")) as { version: string };
  return { version, root, main: join(root, "dist", "command", "main.js"), fromNpx: root.split(sep).includes("_npx") };
}

/** Marks our launcher, so another program's `botdesk` is never replaced. */
const MARK = "# BotDesk's command (https://github.com/alihassan-coder/botdesk)";

/** The program to use from now on: this one, or its own copy when this one runs from npx's cache. Not on Windows. */
export function settle(program: Program, places: Places, node: string): Program {
  if (!program.fromNpx || process.platform === "win32") return program;
  const next = `${places.program}.new`;
  rmSync(next, { recursive: true, force: true });
  mkdirSync(dirname(places.program), { recursive: true });
  cpSync(program.root, next, { recursive: true });
  rmSync(places.program, { recursive: true, force: true });
  renameSync(next, places.program);
  const copy = programAt(places.program);
  writeLauncher(copy, places.launcher, node);
  return copy;
}

function writeLauncher(program: Program, file: string, node: string): void {
  if (existsSync(file) && !isOurs(file)) return;
  const quoted = (text: string) => `'${text.replaceAll("'", `'\\''`)}'`;
  // A Node.js that was updated may have moved: then the one the terminal finds.
  const script = ["#!/bin/sh", MARK, `node=${quoted(node)}`, `[ -x "$node" ] || node=node`, `exec "$node" ${quoted(program.main)} "$@"`, ""].join("\n");
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, script, { mode: 0o755 });
  chmodSync(file, 0o755);
}

function isOurs(launcher: string): boolean {
  try {
    return readFileSync(launcher, "utf8").includes(MARK);
  } catch {
    return false;
  }
}

/**
 * What a person types to start this program again: `botdesk` when the terminal finds this one by that
 * name (on Linux the desktop app is called that too), else its full path.
 */
export function callIt(program: Program, places: Places, path: string | undefined): string {
  if (program.root !== places.program && !(program.fromNpx && isOurs(places.launcher))) return "botdesk";
  if (!isOurs(places.launcher)) return `node ${join(places.program, "dist", "command", "main.js")}`;
  const found = folders(path).map((folder) => join(folder, "botdesk")).find((file) => existsSync(file));
  return found === places.launcher ? "botdesk" : places.launcher;
}

/**
 * The `node` to start this program with later. `process.execPath` is where a link led (Homebrew's
 * `…/Cellar/node/22.1.0/bin/node`), and the next update removes that; the link itself stays.
 */
export function stableNode(execPath: string, path: string | undefined): string {
  const real = (file: string) => {
    try {
      return realpathSync(file);
    } catch {
      return null;
    }
  };
  const name = process.platform === "win32" ? "node.exe" : "node";
  const target = real(execPath);
  return folders(path).map((folder) => join(folder, name)).find((file) => target !== null && real(file) === target) ?? execPath;
}

/** The folders of a PATH that still mean something tomorrow: without the ones npx adds for one command. */
export function lastingFolders(path: string | undefined): string[] {
  return folders(path).filter((folder) => !/[\\/]node_modules[\\/]\.bin[\\/]?$|[\\/]node-gyp-bin[\\/]?$/.test(folder));
}

function folders(path: string | undefined): string[] {
  return [...new Set((path ?? "").split(delimiter).filter((folder) => isAbsolute(folder)))];
}
