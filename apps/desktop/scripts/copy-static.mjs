// The connect and offline screens are plain files: tsc doesn't copy them, so this does (src/static → dist/static).
import { cpSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const desktop = join(dirname(fileURLToPath(import.meta.url)), "..");
rmSync(join(desktop, "dist/static"), { recursive: true, force: true });
cpSync(join(desktop, "src/static"), join(desktop, "dist/static"), { recursive: true });
