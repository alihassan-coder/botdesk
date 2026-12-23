#!/usr/bin/env node
/*
 * `botdesk`: local agents without a window, for a computer that's always on (ADR 0052). Nothing in
 * this folder, and nothing it loads, imports Electron; the app never loads this folder either. Tests
 * check both in the compiled files.
 */
const OLDEST_NODE = 22;

/** Told in a sentence before anything is loaded that an older Node.js may not even read. */
if (Number.parseInt(process.versions.node, 10) < OLDEST_NODE) {
  console.log(`BotDesk needs Node.js ${OLDEST_NODE} or newer. This is ${process.versions.node}. Get a newer one at https://nodejs.org.`);
  process.exitCode = 1;
} else {
  void begin();
}

async function begin(): Promise<void> {
  const { cli } = require("./cli") as typeof import("./cli");
  const { realWorld, withoutToken } = require("./world") as typeof import("./world");
  // Printed to a program that has gone (`botdesk status | head -1`): nothing to say about it.
  process.stdout.on("error", () => undefined);
  // A mistake of ours: a sentence, and an exit code the system's service manager starts it again for.
  process.on("uncaughtException", (error) => {
    process.stderr.write(`BotDesk stopped: ${withoutToken(error.message)}\n`, () => process.exit(1));
  });
  const code = await cli(process.argv.slice(2), realWorld());
  // Not when everything has run out: a check of a tool may still hold on to something.
  process.stdout.write("", () => process.exit(code));
}

export {};
