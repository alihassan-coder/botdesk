import { expect, test } from "@playwright/test";
import { findExecutable, readLoginShellPath, searchFolders, type SearchPlaces } from "../../src/local-agents/process/find-executable";

/** A fake disk: the files that exist, and which of them may run. */
function disk(files: string[], notExecutable: string[] = []) {
  const set = new Set(files.map((f) => f.toLowerCase()));
  const off = new Set(notExecutable.map((f) => f.toLowerCase()));
  return (path: string) => set.has(path.toLowerCase()) && !off.has(path.toLowerCase());
}

const windows: SearchPlaces = {
  platform: "win32",
  home: "C:\\Users\\ali",
  env: {
    Path: 'C:\\Program Files\\Microsoft VS Code\\bin\\copilot-shim;"C:\\Program Files\\Git\\cmd";;C:\\Users\\ali\\AppData\\Roaming\\npm',
    PATHEXT: ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.PS1",
    USERPROFILE: "C:\\Users\\ali",
    APPDATA: "C:\\Users\\ali\\AppData\\Roaming",
  },
};

test.describe("finding a program on Windows", () => {
  const cases: { what: string; names: string[]; files: string[]; found: string | null; reject?: (p: string) => boolean }[] = [
    {
      what: "PATHEXT order: .exe before .cmd, never the file with no extension",
      names: ["codex"],
      files: ["C:\\Users\\ali\\AppData\\Roaming\\npm\\codex", "C:\\Users\\ali\\AppData\\Roaming\\npm\\codex.cmd", "C:\\Users\\ali\\AppData\\Roaming\\npm\\codex.exe"],
      found: "C:\\Users\\ali\\AppData\\Roaming\\npm\\codex.exe",
    },
    {
      what: "a .cmd launcher",
      names: ["opencode"],
      files: ["C:\\Users\\ali\\AppData\\Roaming\\npm\\opencode", "C:\\Users\\ali\\AppData\\Roaming\\npm\\opencode.cmd"],
      found: "C:\\Users\\ali\\AppData\\Roaming\\npm\\opencode.cmd",
    },
    {
      what: "scripts Windows would hand to another program (.js, .vbs, .ps1) don't count",
      names: ["agent"],
      files: ["C:\\Users\\ali\\AppData\\Roaming\\npm\\agent.js", "C:\\Users\\ali\\AppData\\Roaming\\npm\\agent.ps1", "C:\\Users\\ali\\AppData\\Roaming\\npm\\agent.vbs"],
      found: null,
    },
    {
      what: "the usual install folder ~/.local/bin, even when it isn't on PATH",
      names: ["claude"],
      files: ["C:\\Users\\ali\\.local\\bin\\claude.exe"],
      found: "C:\\Users\\ali\\.local\\bin\\claude.exe",
    },
    {
      what: "quoted PATH entries",
      names: ["git"],
      files: ["C:\\Program Files\\Git\\cmd\\git.exe"],
      found: "C:\\Program Files\\Git\\cmd\\git.exe",
    },
    {
      what: "VS Code's copilot shim is skipped, and the real Copilot CLI later on PATH is found",
      names: ["copilot"],
      files: ["C:\\Program Files\\Microsoft VS Code\\bin\\copilot-shim\\copilot.exe", "C:\\Users\\ali\\AppData\\Roaming\\npm\\copilot.cmd"],
      found: "C:\\Users\\ali\\AppData\\Roaming\\npm\\copilot.cmd",
      reject: (p) => /[\\/]copilot-shim[\\/]/i.test(p),
    },
    {
      what: "only the shim: not installed",
      names: ["copilot"],
      files: ["C:\\Program Files\\Microsoft VS Code\\bin\\copilot-shim\\copilot.exe"],
      found: null,
      reject: (p) => /[\\/]copilot-shim[\\/]/i.test(p),
    },
    {
      what: "the first name wins; the second is a fallback",
      names: ["agy", "antigravity"],
      files: ["C:\\Users\\ali\\AppData\\Roaming\\npm\\antigravity.cmd"],
      found: "C:\\Users\\ali\\AppData\\Roaming\\npm\\antigravity.cmd",
    },
    { what: "nothing installed", names: ["claude"], files: [], found: null },
  ];
  for (const c of cases) {
    test(c.what, () => {
      expect(findExecutable(c.names, searchFolders(windows), disk(c.files), c.reject)).toBe(c.found);
    });
  }
});

test.describe("finding a program on macOS and Linux", () => {
  const mac: SearchPlaces = { platform: "darwin", home: "/Users/ali", env: { PATH: "/usr/bin:/bin" }, loginShellPath: "/Users/ali/.nvm/versions/node/v22/bin:/usr/bin" };

  test("the login shell's PATH and the usual install folders are searched too", () => {
    const search = searchFolders(mac);
    const folders = search.folders;
    expect(folders).toEqual(
      expect.arrayContaining(["/usr/bin", "/Users/ali/.nvm/versions/node/v22/bin", "/Users/ali/.local/bin", "/Users/ali/.npm-global/bin", "/opt/homebrew/bin", "/usr/local/bin", "/Users/ali/.opencode/bin", "/Users/ali/.claude/local"]),
    );
    expect(folders.filter((f) => f === "/usr/bin")).toHaveLength(1);
    expect(findExecutable(["codex"], search, disk(["/Users/ali/.nvm/versions/node/v22/bin/codex"]))).toBe("/Users/ali/.nvm/versions/node/v22/bin/codex");
    expect(findExecutable(["claude"], search, disk(["/Users/ali/.claude/local/claude"]))).toBe("/Users/ali/.claude/local/claude");
  });

  test("a file that may not run doesn't count", () => {
    const search = searchFolders(mac);
    expect(findExecutable(["opencode"], search, disk(["/usr/bin/opencode", "/opt/homebrew/bin/opencode"], ["/usr/bin/opencode"]))).toBe("/opt/homebrew/bin/opencode");
  });
});

test.describe("the login shell's PATH", () => {
  test("is read between markers, so a chatty shell profile doesn't matter", async () => {
    const calls: { file: string; args: readonly string[] }[] = [];
    const path = await readLoginShellPath("/bin/zsh", async (file, args) => {
      calls.push({ file, args });
      return { code: 0, stdout: `Welcome!\n__BOTDESK_PATH__/opt/homebrew/bin:/usr/bin__BOTDESK_PATH__\n` };
    });
    expect(path).toBe("/opt/homebrew/bin:/usr/bin");
    expect(calls[0].file).toBe("/bin/zsh");
    expect(calls[0].args[0]).toBe("-ilc");
  });

  test("gives up quietly when the shell fails or answers nonsense", async () => {
    expect(await readLoginShellPath("/bin/zsh", async () => ({ code: 1, stdout: "" }))).toBeNull();
    expect(await readLoginShellPath("/bin/zsh", async () => ({ code: 0, stdout: "no markers" }))).toBeNull();
    expect(
      await readLoginShellPath("/bin/zsh", async () => {
        throw new Error("timed out");
      }),
    ).toBeNull();
    expect(await readLoginShellPath(undefined, async () => ({ code: 0, stdout: "" }))).toBeNull();
  });
});
