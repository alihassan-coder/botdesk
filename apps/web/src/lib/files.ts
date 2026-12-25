import type { Bot, BotFile, FilePart } from "@/data/types";
import { formatBytes } from "./format";

/** Where a list of Files lives: one bot's folder, or the shared one every bot can read. */
export interface FileFolder {
  /** The store's key for its list (`useFileList`, `loadFiles`): the bot's id, or "" for the shared folder. */
  key: string;
  /** The bot whose folder it is; none for the shared folder. */
  botId?: string;
  /** "Shared", or the bot's name. */
  name: string;
  /** Where it is in storage: "botdesk/_shared/", "botdesk/scout/". */
  path: string;
  /** In a sentence: "the shared folder", "Scout's folder". */
  phrase: string;
  /** The name of its list: "Shared files", "Scout's files". */
  listName: string;
}

export const SHARED_FOLDER: FileFolder = {
  key: "",
  name: "Shared",
  path: "botdesk/_shared/",
  phrase: "the shared folder",
  listName: "Shared files",
};

export function botFolder(bot: Pick<Bot, "id" | "name" | "handle">): FileFolder {
  return {
    key: bot.id,
    botId: bot.id,
    name: bot.name,
    path: `botdesk/${bot.handle}/`,
    phrase: `${bot.name}'s folder`,
    listName: `${bot.name}'s files`,
  };
}

/** How full a folder is: "3 files · 24 KB", "1 file · 190 B", or "Empty". */
export function folderSummary(items: Pick<BotFile, "sizeBytes">[]): string {
  if (items.length === 0) return "Empty";
  const bytes = items.reduce((total, f) => total + f.sizeBytes, 0);
  return `${items.length} ${items.length === 1 ? "file" : "files"} · ${formatBytes(bytes)}`;
}

/**
 * Where the folder really is: its files say (the API names a bot's folder "<handle>-<id>" when the
 * handle once belonged to another bot), else where it would be.
 */
export function folderPathOf(folder: FileFolder, items: Pick<BotFile, "folder">[]): string {
  return items[0]?.folder ? `${items[0].folder}/` : folder.path;
}

/** The Files page with this folder open: a bot's, or the shared one. */
export const filesPageFor = (botId?: string) => (botId ? `/files?folder=${botId}` : "/files");

const KINDS: [RegExp, string][] = [
  [/spreadsheetml|ms-excel/, "Excel workbook"],
  [/wordprocessingml|msword/, "Word document"],
  [/presentationml|ms-powerpoint/, "PowerPoint slides"],
  [/^application\/pdf/, "PDF"],
  [/^image\//, "Picture"],
  [/^video\//, "Video"],
  [/^audio\//, "Sound"],
  [/^text\/csv/, "CSV table"],
  [/^text\//, "Text"],
  [/zip|compressed|tar/, "Archive"],
];

/** What a file is, in words people use: "Excel workbook". By its ending when its type says nothing: "DWG file". */
export function fileKind({ contentType, path }: Pick<FilePart, "contentType" | "path">): string {
  const known = KINDS.find(([type]) => type.test(contentType.toLowerCase()));
  if (known) return known[1];
  const ending = /\.(\w{1,5})$/.exec(path)?.[1];
  return ending ? `${ending.toUpperCase()} file` : "File";
}
