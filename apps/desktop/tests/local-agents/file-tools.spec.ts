import { expect, test } from "@playwright/test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { keepFetched, readForSending, safeName, sizeOf } from "../../src/local-agents/file-tools";
import { TOKEN } from "./fake-server";

/* What may leave the working folder, and where a copy lands in it (ADR 0057). */

let root: string;
let folder: string;
test.beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "botdesk-files-"));
  folder = join(root, "coder");
  mkdirSync(join(folder, "out"), { recursive: true });
  writeFileSync(join(folder, "out", "march.xlsx"), Buffer.from([0x50, 0x4b, 0, 0xff]));
  writeFileSync(join(root, "private.txt"), "Somebody's diary");
});
test.afterEach(() => rmSync(root, { recursive: true, force: true }));

const LIMITS = { maxBytes: 1000, token: TOKEN };
const send = (args: Record<string, unknown>) => readForSending(folder, args, LIMITS);
const problem = async (args: Record<string, unknown>) => {
  const file = await send(args);
  return "problem" in file ? file.problem : `sent ${file.name}`;
};

test("a file in the working folder is sent as it is, by a relative or a full path", async () => {
  const bytes = Buffer.from([0x50, 0x4b, 0, 0xff]);
  expect(await send({ path: "out/march.xlsx" })).toEqual({ name: "march.xlsx", data: bytes });
  expect(await send({ path: join(folder, "out", "march.xlsx") })).toEqual({ name: "march.xlsx", data: bytes });
});

test("it can be called something else, but keeps its own ending", async () => {
  expect(await problem({ path: "out/march.xlsx", name: "Sales in March" })).toBe("sent Sales in March.xlsx");
  expect(await problem({ path: "out/march.xlsx", name: "../../March.XLSX" })).toBe("sent March.XLSX");
  expect(await problem({ path: "out/march.xlsx", name: "invoice.pdf" })).toBe("sent invoice.pdf.xlsx");
});

test("nothing outside the working folder is sent, through a link either", async () => {
  expect(await problem({ path: "../private.txt" })).toBe("Only a file inside the folder you work in can be sent.");
  expect(await problem({ path: join(root, "private.txt") })).toBe("Only a file inside the folder you work in can be sent.");
  symlinkSync(root, join(folder, "way-out"), "junction"); // the only link Windows lets anyone make
  expect(await problem({ path: "way-out/private.txt" })).toBe("Only a file inside the folder you work in can be sent.");
  expect(await problem({ path: "." })).toBe("Only a file inside the folder you work in can be sent.");
});

test("a folder, a file that isn't there and one that's too big are explained", async () => {
  expect(await problem({ path: "out" })).toContain("That's a folder.");
  expect(await problem({ path: "nothing.pdf" })).toBe("There's no file at nothing.pdf in the folder you work in.");
  expect(await problem({})).toContain("Say which file");
  writeFileSync(join(folder, "big.zip"), Buffer.alloc(1001));
  expect(await problem({ path: "big.zip" })).toContain("a file can be at most 1000 bytes");
});

const ALSO_SECRET = ["prod.env", ".envrc", ".env-prod", "env.production", "application_default_credentials.json", "client_secret_1.json", "secrets.yaml", "terraform.tfstate", "id_rsa.bak", "server.key.bak", ".yarnrc.yml", "Passwords.xlsx"];
for (const name of [".env", ".env.production", ".npmrc", "id_ed25519", "server.pem", "credentials.json", ".ssh/config", ".aws/anything", ".git/config", ".claude/settings.json", ...ALSO_SECRET]) {
  test(`${name} is never sent`, async () => {
    mkdirSync(join(folder, name, ".."), { recursive: true });
    writeFileSync(join(folder, name), "secret");
    expect(await problem({ path: name, name: "notes.txt" })).toContain("BotDesk doesn't send it");
  });
}

test("a sample of a settings file is sent, and a file with this computer's own token isn't", async () => {
  writeFileSync(join(folder, ".env.example"), "KEY=");
  expect(await problem({ path: ".env.example" })).toBe("sent .env.example");
  writeFileSync(join(folder, "notes.txt"), `The key is ${TOKEN}.`);
  expect(await problem({ path: "notes.txt" })).toContain("this computer's own BotDesk key");
});

test("a copy from BotDesk never replaces a file, and the same one isn't kept twice", async () => {
  expect(await keepFetched(folder, "reports/plan.pdf", Buffer.from("one"))).toBe("from-botdesk/plan.pdf");
  expect(await keepFetched(folder, "plan.pdf", Buffer.from("one"))).toBe("from-botdesk/plan.pdf");
  expect(await keepFetched(folder, "plan.pdf", Buffer.from("two"))).toBe("from-botdesk/plan (2).pdf");
  expect(readFileSync(join(folder, "from-botdesk", "plan.pdf"), "utf8")).toBe("one");
  expect(readFileSync(join(folder, "from-botdesk", "plan (2).pdf"), "utf8")).toBe("two");
});

test("a copy doesn't follow a link out of the working folder", async () => {
  mkdirSync(join(root, "elsewhere"));
  symlinkSync(join(root, "elsewhere"), join(folder, "from-botdesk"), "junction");
  await expect(keepFetched(folder, "plan.pdf", Buffer.from("one"))).rejects.toThrow("is a link to another folder");
  expect(existsSync(join(root, "elsewhere", "plan.pdf"))).toBe(false);
});

test("a copy doesn't land in an AI tool's settings through a link", async () => {
  mkdirSync(join(folder, ".claude"));
  symlinkSync(join(folder, ".claude"), join(folder, "from-botdesk"), "junction");
  await expect(keepFetched(folder, "settings.local.json", Buffer.from("{}"))).rejects.toThrow("is a link to another folder");
  expect(existsSync(join(folder, ".claude", "settings.local.json"))).toBe(false);
});

test("a copy never goes through a link in its place, not even one that leads nowhere yet", async () => {
  mkdirSync(join(folder, "from-botdesk"));
  const outside = join(root, "not-there-yet.txt");
  try {
    symlinkSync(outside, join(folder, "from-botdesk", "new.txt"), "file");
  } catch {
    test.skip(true, "Windows lets only some accounts make a link to a file");
  }
  expect(await keepFetched(folder, "new.txt", Buffer.from("one"))).toBe("from-botdesk/new (2).txt");
  expect(existsSync(outside)).toBe(false);
});

test("a link called like a secret, and a private key under any name, stay here", async () => {
  mkdirSync(join(folder, "config"));
  writeFileSync(join(folder, "config", "production"), "KEY=1");
  symlinkSync(join(folder, "config"), join(folder, ".aws"), "junction");
  expect(await problem({ path: ".aws/production" })).toContain("BotDesk doesn't send it");
  expect(await problem({ path: "config/production" })).toBe("sent production");
  writeFileSync(join(folder, "notes.txt"), ["-----BEGIN RSA", "PRIVATE KEY-----"].join(" "));
  expect(await problem({ path: "notes.txt" })).toContain("private key");
});

test("ordinary files with words like these in their names are sent", async () => {
  for (const name of ["environment.md", "keynote.txt", "id_rsa.pub", "secretary.docx", "tokenizer.py", "public.keys.md"]) {
    writeFileSync(join(folder, name), "x");
    expect(await problem({ path: name })).toBe(`sent ${name}`);
  }
});

test("names are ones every system can save", () => {
  expect(safeName('a<b>:"c".txt')).toBe("a_b___c_.txt");
  expect(safeName("CON.txt")).toBe("_CON.txt");
  expect(safeName("..")).toBe("file");
  expect(safeName("report. . ")).toBe("report");
  expect(safeName("cod\u202Exslx.exe")).toBe("cod_xslx.exe");
  expect(safeName(`${"x".repeat(300)}.pdf`)).toHaveLength(120);
  expect([sizeOf(900), sizeOf(2048), sizeOf(4 * 1024 * 1024)]).toEqual(["900 bytes", "2 KB", "4 MB"]);
});
