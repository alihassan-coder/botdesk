import { expect, test } from "@playwright/test";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { planLaunch, quoteForCmd, runToEnd, startProcess, UnsafeArgumentError } from "../../src/local-agents/process/spawn";

test.describe("quoting for cmd.exe", () => {
  const cases: [string, string][] = [
    ["app-server", '"app-server"'],
    ["--model", '"--model"'],
    ["", '""'],
    ["opencode/big-pickle", '"opencode/big-pickle"'],
    ["C:\\Program Files (x86)\\npm\\codex.cmd", '"C:\\Program Files (x86)\\npm\\codex.cmd"'],
    ["C:\\Users\\A&B\\Temp", '"C:\\Users\\A&B\\Temp"'],
    ["C:\\Users\\ali\\Temp\\", '"C:\\Users\\ali\\Temp\\\\"'],
    ["C:\\dir\\\\", '"C:\\dir\\\\\\\\"'],
    ["a|b<c>d", '"a|b<c>d"'],
  ];
  for (const [arg, quoted] of cases) {
    test(`${JSON.stringify(arg)} → ${quoted}`, () => expect(quoteForCmd(arg)).toBe(quoted));
  }

  test("characters cmd.exe would still read inside quotes are refused", () => {
    for (const bad of ['say "hi"', "100%", "%PATH%", "wow!", "a^b", "line\nbreak", "cr\rhere", "nul\u0000", "tab\tx"]) {
      expect(() => quoteForCmd(bad), JSON.stringify(bad)).toThrow(UnsafeArgumentError);
    }
  });
});

test.describe("how a program starts", () => {
  test(".cmd and .bat launchers go through cmd.exe, everything quoted", () => {
    expect(planLaunch({ command: "C:\\npm\\codex.cmd", args: ["app-server"] }, "win32", "C:\\Windows")).toEqual({
      file: "C:\\Windows\\System32\\cmd.exe",
      args: ["/d", "/s", "/v:off", "/c", '""C:\\npm\\codex.cmd" "app-server""'],
      windowsVerbatimArguments: true,
    });
    expect(planLaunch({ command: "C:\\tools\\agy.BAT", args: [] }, "win32", "C:\\Windows").args.at(-1)).toBe('""C:\\tools\\agy.BAT""');
  });

  test("programs start directly, with no shell", () => {
    expect(planLaunch({ command: "C:\\Users\\ali\\.local\\bin\\claude.exe", args: ["-p", "--model", "sonnet"] }, "win32", "C:\\Windows")).toEqual({
      file: "C:\\Users\\ali\\.local\\bin\\claude.exe",
      args: ["-p", "--model", "sonnet"],
      windowsVerbatimArguments: false,
    });
    expect(planLaunch({ command: "/usr/local/bin/codex", args: ["app-server"] }, "darwin")).toEqual({ file: "/usr/local/bin/codex", args: ["app-server"], windowsVerbatimArguments: false });
  });

  test("a launcher with an unsafe argument doesn't start at all", () => {
    expect(() => planLaunch({ command: "C:\\npm\\codex.cmd", args: ["%USERPROFILE%"] }, "win32", "C:\\Windows")).toThrow(UnsafeArgumentError);
  });
});

test.describe("running programs", () => {
  let dir: string;
  test.beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "botdesk-spawn-test-"));
  });
  test.afterEach(() => rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }));

  test("arguments reach a .cmd launcher exactly as given, even in a folder with spaces, & and ()", async () => {
    test.skip(process.platform !== "win32", "cmd.exe is Windows only");
    const folder = join(dir, "A & B (x86)");
    mkdirSync(folder);
    const echo = join(folder, "echo-args.js");
    writeFileSync(echo, "process.stdout.write(JSON.stringify(process.argv.slice(2)))");
    // The same shape npm writes for global installs.
    const launcher = join(folder, "agent.cmd");
    writeFileSync(launcher, `@ECHO off\r\n"${process.execPath}" "%~dp0\\echo-args.js" %*\r\n`);
    const args = ["plain", "two words", `${folder}\\`, "--model=opencode/big-pickle@x+y", "a&b|c<d>e(f)", ""];
    const result = await runToEnd({ command: launcher, args, env: process.env }, { timeoutMs: 15_000 });
    expect(result.code).toBe(0);
    expect(JSON.parse(result.stdout)).toEqual(args);
  });

  test("input goes in on stdin, and a program that runs too long is stopped", async () => {
    const cat = join(dir, "cat.js");
    writeFileSync(cat, "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>process.stdout.write(s.toUpperCase()))");
    const done = await runToEnd({ command: process.execPath, args: [cat], env: process.env }, { timeoutMs: 10_000, input: "hello" });
    expect(done).toMatchObject({ code: 0, stdout: "HELLO", timedOut: false });

    const started = Date.now();
    const slow = await runToEnd({ command: process.execPath, args: ["-e", "setTimeout(()=>{}, 60000)"], env: process.env }, { timeoutMs: 500 });
    expect(slow.timedOut).toBe(true);
    expect(Date.now() - started).toBeLessThan(8_000);
  });

  test("a program that isn't there fails without throwing", async () => {
    const result = await runToEnd({ command: join(dir, "missing.exe"), args: [], env: process.env }, { timeoutMs: 5_000 });
    expect(result.code).toBeNull();
    expect(result.error).toBeTruthy();
  });

  test("stop ends the program and everything it started", async () => {
    const pids = join(dir, "pids.txt");
    const parent = join(dir, "parent.js");
    writeFileSync(
      parent,
      `const { spawn } = require("node:child_process");
       const child = spawn(process.execPath, ["-e", "setInterval(()=>{}, 1000)"], { stdio: "ignore" });
       require("node:fs").writeFileSync(${JSON.stringify(pids)}, process.pid + " " + child.pid);
       setInterval(() => {}, 1000);`,
    );
    const running = startProcess({ command: process.execPath, args: [parent], env: process.env });
    await expect.poll(() => readFileSafe(pids), { timeout: 10_000 }).toMatch(/^\d+ \d+$/);
    const [parentPid, childPid] = readFileSync(pids, "utf8").split(" ").map(Number);
    expect(isAlive(childPid)).toBe(true);

    await running.stop();
    expect((await running.exited).code === 0).toBe(false);
    await expect.poll(() => isAlive(parentPid) || isAlive(childPid), { timeout: 10_000 }).toBe(false);
  });

  /** A program that prints a line, leaves a background child holding its output, and ends with code 3. */
  function leavesChild(name: string): string {
    const file = join(dir, `${name}.js`);
    writeFileSync(
      file,
      // On Windows a child that isn't detached dies with its parent (Node's job object), so a leftover is a
      // detached one; on macOS and Linux a leftover we can reach is one still in the program's process group.
      `const { spawn } = require("node:child_process");
       const child = spawn(process.execPath, ["-e", "setInterval(()=>{}, 1000)"], { stdio: ["ignore", "inherit", "inherit"], detached: process.platform === "win32" });
       child.unref();
       process.stdout.write("child " + child.pid + "\\n", () => process.exit(3));`,
    );
    return file;
  }

  async function endsInTime(request: Parameters<typeof startProcess>[0]): Promise<number> {
    const started = Date.now();
    const running = startProcess(request);
    let output = "";
    running.stdout.setEncoding("utf8").on("data", (chunk: string) => (output += chunk));
    const exit = await running.exited;
    expect(exit.code).toBe(3);
    expect(Date.now() - started).toBeLessThan(15_000); // not held until the child ends (it never does)
    expect(output).toMatch(/^child \d+/); // what it wrote before ending still arrives
    return Number(/child (\d+)/.exec(output)![1]);
  }

  test("a program that ends but leaves a background child holding its output still counts as ended", async () => {
    // Through a .cmd launcher on Windows, as npm installs the tools: cmd.exe, then node, then the child.
    const program = leavesChild("leaves-child");
    const launcher = process.platform === "win32" ? join(dir, "leaves-child.cmd") : null;
    if (launcher) writeFileSync(launcher, `@"${process.execPath}" "${program}" %*\r\n`);
    const childPid = await endsInTime(launcher ? { command: launcher, args: [], env: process.env } : { command: process.execPath, args: [program], env: process.env });
    // On Windows the launcher that started it has ended too, so nothing links it to us any more: the test ends it.
    if (isAlive(childPid)) process.kill(childPid);
  });

  test("a background child left holding the output is stopped", async () => {
    const childPid = await endsInTime({ command: process.execPath, args: [leavesChild("leaves-child-direct")], env: process.env });
    await expect.poll(() => isAlive(childPid), { timeout: 15_000 }).toBe(false);
  });
});

function readFileSafe(file: string): string {
  try {
    return readFileSync(file, "utf8");
  } catch {
    return "";
  }
}

function isAlive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}
