// Which compiled files a program loads, found by following its `require`s from its first file. The archive
// holds exactly those, and the tests check with it that the command and the app keep to themselves.
import { existsSync, readFileSync } from "node:fs";
import { builtinModules } from "node:module";
import { dirname, resolve } from "node:path";

const REQUIRE = /\brequire\("([^"]+)"\)/g;

/** The files `entry` loads, itself first, and the packages it needs that aren't Node.js's own. */
export function filesOf(entry) {
  const files = new Set([resolve(entry)]);
  const packages = new Set();
  for (const file of files) {
    for (const [, wanted] of readFileSync(file, "utf8").matchAll(REQUIRE)) {
      if (!wanted.startsWith(".")) {
        if (!wanted.startsWith("node:") && !builtinModules.includes(wanted)) packages.add(wanted);
        continue;
      }
      const target = resolve(dirname(file), wanted);
      const found = [`${target}.js`, resolve(target, "index.js"), target].find((each) => existsSync(each));
      if (!found) throw new Error(`${file} loads ${wanted}, which isn't there. Build first: pnpm --filter @botdesk/desktop build`);
      files.add(found);
    }
  }
  return { files: [...files], packages: [...packages] };
}
