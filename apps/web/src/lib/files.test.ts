import { describe, expect, it } from "vitest";
import { SHARED_FOLDER, botFolder, fileKind, filesPageFor, folderPathOf, folderSummary } from "./files";

describe("folders", () => {
  it("the shared folder is the store's empty key and has no bot", () => {
    expect(SHARED_FOLDER).toMatchObject({ key: "", name: "Shared", path: "botdesk/_shared/" });
    expect(SHARED_FOLDER.botId).toBeUndefined();
  });

  it("a bot's folder is named after its handle", () => {
    expect(botFolder({ id: "b1", name: "Scout", handle: "scout" })).toEqual({
      key: "b1", botId: "b1", name: "Scout", path: "botdesk/scout/", phrase: "Scout's folder", listName: "Scout's files",
    });
  });
});

describe("fileKind", () => {
  it("says what a file is, by its type or else by its ending", () => {
    const office = "application/vnd.openxmlformats-officedocument.";
    expect(fileKind({ path: "a.docx", contentType: `${office}wordprocessingml.document` })).toBe("Word document");
    expect(fileKind({ path: "a.xlsx", contentType: `${office}spreadsheetml.sheet` })).toBe("Excel workbook");
    expect(fileKind({ path: "a.pptx", contentType: `${office}presentationml.presentation` })).toBe("PowerPoint slides");
    expect(fileKind({ path: "a.pdf", contentType: "application/pdf" })).toBe("PDF");
    expect(fileKind({ path: "house.dwg", contentType: "application/octet-stream" })).toBe("DWG file");
    expect(fileKind({ path: "README", contentType: "application/octet-stream" })).toBe("File");
  });
});

describe("filesPageFor", () => {
  it("opens the bot's folder, or the shared one", () => {
    expect([filesPageFor("b1"), filesPageFor()]).toEqual(["/files?folder=b1", "/files"]);
  });
});

describe("folderSummary", () => {
  it("counts the files and adds up their sizes", () => {
    expect(folderSummary([{ sizeBytes: 20_000 }, { sizeBytes: 4_576 }])).toBe("2 files · 24 KB");
    expect(folderSummary([{ sizeBytes: 190 }])).toBe("1 file · 190 B");
  });

  it("says when there's nothing in it", () => {
    expect(folderSummary([])).toBe("Empty");
  });
});

describe("folderPathOf", () => {
  const scout = botFolder({ id: "b1", name: "Scout", handle: "scout" });

  it("is where the folder's files are", () => {
    expect(folderPathOf(scout, [{ folder: "botdesk/scout-1a2b3c4d" }])).toBe("botdesk/scout-1a2b3c4d/");
  });

  it("is where it would be while it's empty", () => {
    expect(folderPathOf(scout, [])).toBe("botdesk/scout/");
  });
});
