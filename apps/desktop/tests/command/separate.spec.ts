import { expect, test } from "@playwright/test";
import { join, relative, sep } from "node:path";
import { pathToFileURL } from "node:url";

const desktop = join(__dirname, "../..");
const compiled = async (entry: string) => {
  const script = pathToFileURL(join(desktop, "scripts", "command-files.mjs")).href;
  const { filesOf } = (await import(script)) as { filesOf(entry: string): { files: string[]; packages: string[] } };
  const { files, packages } = filesOf(join(desktop, "dist", entry));
  return { files: files.map((file) => relative(join(desktop, "dist"), file).split(sep).join("/")), packages };
};

test("the command loads neither Electron nor any other package, only its own files and Node.js", async () => {
  const { files, packages } = await compiled("command/main.js");
  expect(packages).toEqual([]);
  expect(files).toContain("local-agents/runner.js"); // the same code as the app's, not a copy
  expect(files).not.toContain("local-agents/index.js"); // the file that plugs Electron in
});

test("the app never loads the file that keeps a link unencrypted, nor anything else of the command", async () => {
  for (const entry of ["main.js", "preload.js"]) {
    const { files } = await compiled(entry);
    expect(files.filter((file) => file.startsWith("command/")), entry).toEqual([]);
  }
  expect((await compiled("main.js")).files).toContain("local-agents/link-store.js"); // the app's own, encrypted or in memory
});

test("the installers leave the command out", () => {
  const { files } = require("../../electron-builder.config.cjs") as { files: string[] };
  expect(files.indexOf("!dist/command/**")).toBeGreaterThan(files.indexOf("dist/**/*"));
});
