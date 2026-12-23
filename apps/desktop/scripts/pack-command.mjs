// Makes the `botdesk` command's archive (ADR 0052): node scripts/pack-command.mjs [folder], after a build.
// One file, botdesk-command.tgz: the compiled code the command loads, a package.json that names it, the
// licence and a README. No dependencies, so npm fetches nothing else. The desktop release holds it.
import { execSync } from "node:child_process";
import { copyFileSync, cpSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { filesOf } from "./command-files.mjs";

const desktop = join(dirname(fileURLToPath(import.meta.url)), "..");
const target = resolve(process.argv[2] ?? join(desktop, "release"));
const { version, license, homepage, repository, author } = JSON.parse(readFileSync(join(desktop, "package.json"), "utf8"));

const { files, packages } = filesOf(join(desktop, "dist/command/main.js"));
if (packages.length > 0) throw new Error(`The command may only load Node.js's own modules, but it loads: ${packages.join(", ")}`);

const folder = mkdtempSync(join(tmpdir(), "botdesk-command-"));
try {
  for (const file of files) {
    const place = join(folder, relative(desktop, file));
    mkdirSync(dirname(place), { recursive: true });
    copyFileSync(file, place);
  }
  copyFileSync(join(desktop, "command-readme.md"), join(folder, "README.md"));
  copyFileSync(join(desktop, "../../LICENSE"), join(folder, "LICENSE"));
  const manifest = {
    name: "botdesk-command",
    version,
    description: "Your BotDesk bots at work on a computer of your own that's always on, on the AI plan you already have.",
    license,
    author,
    homepage,
    repository,
    bin: { botdesk: "dist/command/main.js" },
    engines: { node: ">=22" },
  };
  writeFileSync(join(folder, "package.json"), `${JSON.stringify(manifest, null, 2)}\n`);

  const packed = execSync("npm pack --json --ignore-scripts", { cwd: folder, encoding: "utf8" });
  const [{ filename, size, entryCount }] = Object.values(JSON.parse(packed));
  mkdirSync(target, { recursive: true });
  const archive = join(target, "botdesk-command.tgz");
  rmSync(archive, { force: true });
  try {
    renameSync(join(folder, filename), archive);
  } catch {
    cpSync(join(folder, filename), archive); // the temp folder is on another disk
  }
  console.log(`${archive}: botdesk ${version}, ${entryCount} files, ${Math.round(size / 1024)} KB`);
} finally {
  rmSync(folder, { recursive: true, force: true });
}
