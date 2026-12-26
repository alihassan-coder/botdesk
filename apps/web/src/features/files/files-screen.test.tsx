import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot } from "@/data/store";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { Toaster } from "@/components/ui/sonner";
import { FilesScreen } from "./files-screen";

const MB = 1024 * 1024;

/**
 * jsdom can't open or draw a picture (e2e/files.desktop.spec.ts does it in a real browser). Here every picture
 * opens as a 6000 × 4000 one, and drawing it gives a JPEG whose size follows from its width.
 */
function pretendToDraw(bytesFor: (width: number) => number) {
  vi.stubGlobal("Image", class { src = ""; naturalWidth = 6000; naturalHeight = 4000; decode = async () => {}; });
  vi.stubGlobal("URL", class extends URL { static createObjectURL = () => "blob:photo"; static revokeObjectURL = () => {}; });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ fillRect() {}, drawImage() {} } as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (this: HTMLCanvasElement, done, type) {
    done(new Blob([new Uint8Array(bytesFor(this.width))], { type }));
  });
}

const folderNames = () =>
  within(screen.getByRole("list", { name: "Folders" })).getAllByRole("button").map((b) => b.querySelector(".truncate")?.textContent);

describe("FilesScreen in the demo", () => {
  beforeEach(async () => {
    await actions.signIn("ali@acme.dev", "botdesk123");
  });

  it("lists Shared first, then one folder per bot, each with how full it is", async () => {
    renderUI(<FilesScreen />);
    expect(folderNames()).toEqual(["Shared", "Chief", "Inbox Manager", "Sales Outbound", "Talent Scout", "Expense Manager", "Bug Fixer", "Office Manager"]);
    expect(await screen.findByRole("button", { name: /^Inbox Manager 3 files · / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Talent Scout 1 file · / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Shared Empty" })).toHaveAttribute("aria-current", "true");
  });

  it("opens on the folder a file's card in chat points at", async () => {
    renderUI(<FilesScreen folder="b_sales" />);
    expect(await screen.findByRole("button", { name: /^Sales Outbound 1 file/ })).toHaveAttribute("aria-current", "true");
  });

  it("opens on Shared, which says what goes there", () => {
    renderUI(<FilesScreen />);
    const shared = screen.getByRole("region", { name: "Shared" });
    expect(within(shared).getByText("Every bot in Acme Labs can read these.")).toBeInTheDocument();
    expect(within(shared).getByText("botdesk/_shared/")).toBeInTheDocument();
    expect(within(shared).getByText("Files every bot can read. Upload a brand guide or price list here.")).toBeInTheDocument();
  });

  it("picking a bot's folder shows its files", async () => {
    const { user } = renderUI(<FilesScreen />);
    await user.click(await screen.findByRole("button", { name: /^Inbox Manager/ }));
    const panel = screen.getByRole("region", { name: "Inbox Manager" });
    expect(within(panel).getByText("botdesk/inbox/")).toBeInTheDocument();
    expect(within(within(panel).getByRole("list", { name: "Inbox Manager's files" })).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByRole("button", { name: /^Inbox Manager/ })).toHaveAttribute("aria-current", "true");
  });

  it("uploads into Shared, for every bot", async () => {
    const { user } = renderUI(<FilesScreen />);
    await user.upload(screen.getByLabelText("Upload files to Shared"), new File(["# Brand"], "brand-guide.md", { type: "text/markdown" }));

    const list = await screen.findByRole("list", { name: "Shared files" });
    expect(within(list).getByTitle("brand-guide.md")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Shared 1 file · 7 B" })).toBeInTheDocument();
    expect(getStoreSnapshot().fileLists[""].items[0]).toMatchObject({ path: "brand-guide.md", folder: "botdesk/_shared" });
    expect(getStoreSnapshot().fileLists[""].items[0].botId).toBeUndefined();
  });
});

describe("FilesScreen on the API", () => {
  const api = withFakeApi();
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });
  const builtInStorage = { status: 200, body: { provider: "database", s3: null, cloudinary: null, builtIn: { usedBytes: 0, quotaBytes: 100 * MB, fileMaxBytes: 4 * MB }, localAvailable: false, checkedAt: null } };
  const upload = "POST /api/v1/orgs/o1/files";
  const apiFile = (id: string, path: string, botId?: string) => ({
    id, ...(botId ? { botId } : {}), path, folder: botId ? "botdesk/scout" : "botdesk/_shared", contentType: "text/markdown",
    sizeBytes: 2048, available: true, createdAt: "2026-11-23T08:00:00", updatedAt: "2026-11-23T08:00:00",
  });

  it("loads the shared folder and each bot's, and uploads to Shared without a bot", async () => {
    api.routes["GET /api/v1/orgs/o1/files"] = { status: 200, body: [apiFile("f1", "price-list.md")] };
    api.routes["GET /api/v1/orgs/o1/files?botId=b1"] = { status: 200, body: [apiFile("f2", "notes.md", "b1"), apiFile("f3", "leads.md", "b1")] };
    api.routes["POST /api/v1/orgs/o1/files"] = { status: 201, body: apiFile("f4", "brand.md") };
    await signInOnApi();
    const { user } = renderUI(<FilesScreen />);

    expect(await screen.findByRole("button", { name: "Shared 1 file · 2 KB" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Scout 2 files · 4 KB" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "price-list.md" })).toHaveAttribute("href", "http://api.test/api/v1/orgs/o1/files/f1/content");

    await user.upload(screen.getByLabelText("Upload files to Shared"), new File(["# Brand"], "brand.md", { type: "text/markdown" }));
    expect(await screen.findByRole("link", { name: "brand.md" })).toBeInTheDocument();
    const upload = api.sent.find((r) => r.key === "POST /api/v1/orgs/o1/files");
    expect(upload?.body).not.toHaveProperty("botId");
  });

  it("sends a smaller copy of a photo that's too big for the built-in storage, and says so", async () => {
    pretendToDraw((width) => (width > 2000 ? 5 * MB : 2 * MB));
    api.routes["GET /api/v1/orgs/o1/files"] = { status: 200, body: [] };
    api.routes["GET /api/v1/orgs/o1/storage"] = builtInStorage;
    api.routes[upload] = { status: 201, body: apiFile("f5", "receipt.jpg") };
    await signInOnApi();
    const { user } = renderUI(<><FilesScreen /><Toaster /></>);

    const photo = new File([new Uint8Array(6 * MB)], "receipt.png", { type: "image/png" });
    await user.upload(screen.getByLabelText("Upload files to Shared"), photo);
    expect(await screen.findByText("A photo was made smaller to fit.")).toBeInTheDocument();
    const sent = api.sent.find((request) => request.key === upload)?.body as { file: File; path: string; keepBoth: string };
    expect(sent.file).toMatchObject({ size: 2 * MB, type: "image/jpeg" }); // the largest that fits
    // Under a new name, so it never replaces another file that's already called so.
    expect(sent).toMatchObject({ path: "receipt.jpg", keepBoth: "true" });
  });

  it("still says why when a big file can't be made smaller, and sends nothing", async () => {
    api.routes["GET /api/v1/orgs/o1/files"] = { status: 200, body: [] };
    api.routes["GET /api/v1/orgs/o1/storage"] = builtInStorage;
    await signInOnApi();
    const { user } = renderUI(<><FilesScreen /><Toaster /></>);

    await user.upload(screen.getByLabelText("Upload files to Shared"), new File([new Uint8Array(6 * MB)], "report.pdf", { type: "application/pdf" }));
    expect(await screen.findByText("report.pdf: That file is 6.0 MB, and files here can be up to 4.0 MB. Choose a smaller one.")).toBeInTheDocument();
    expect(api.sent.some((request) => request.key === upload)).toBe(false);
  });
});
