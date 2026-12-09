import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { downloadPath } from "@/lib/desktop-release";
import { DESKTOP_RELEASE } from "@/test/desktop-release";
import { renderUI } from "@/test/render";
import { DownloadsPage } from "./downloads-page";
import { LINKS } from "./links";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

const UA = {
  windows: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
  mac: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.1 Safari/605.1.15",
  android: "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Mobile Safari/537.36",
};

/** A visitor on this system (the browser's user agent says which). */
function visitFrom(system: keyof typeof UA, release = DESKTOP_RELEASE) {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(UA[system]);
  return renderUI(<DownloadsPage release={release} />);
}

const hero = () => screen.getByRole("region", { name: "BotDesk on your desktop." });
const card = (system: "Windows" | "macOS" | "Linux") => screen.getByRole("region", { name: system });
/** A system's install steps: the disclosure under its card. */
const steps = (system: "Windows" | "macOS" | "Linux") => within(card(system)).getByRole("group");

afterEach(() => {
  vi.restoreAllMocks();
  window.location.hash = "";
});

describe("DownloadsPage", () => {
  it("offers a Windows visitor the Windows installer first, marks Windows as this computer, and opens its install steps", () => {
    visitFrom("windows");

    expect(within(hero()).getByRole("link", { name: "Download for Windows" })).toHaveAttribute("href", "/downloads/windows");
    expect(within(hero()).getByText("Version 0.1.0 for Windows 10 and 11, 116.3 MB.")).toBeInTheDocument();
    expect(within(card("Windows")).getByText("This computer")).toBeInTheDocument();
    expect(within(card("macOS")).queryByText("This computer")).not.toBeInTheDocument();
    expect(steps("Windows")).toHaveAttribute("open");
    expect(steps("macOS")).not.toHaveAttribute("open");
  });

  it("says what to do once the download starts", async () => {
    const { user } = visitFrom("windows");
    // jsdom can't follow a link off the page; the browser would download the file.
    document.addEventListener("click", (event) => event.preventDefault(), { once: true });

    await user.click(within(hero()).getByRole("link", { name: "Download for Windows" }));

    expect(within(hero()).getByText(/Downloading BotDesk-Setup-0\.1\.0\.exe\./)).toBeInTheDocument();
    expect(within(hero()).getByRole("link", { name: "How to install it" })).toHaveAttribute("href", "#windows");
  });

  it("gives a Mac Apple silicon, with the Intel version one click away", () => {
    visitFrom("mac");

    expect(within(hero()).getByRole("link", { name: "Download for macOS" })).toHaveAttribute("href", "/downloads/mac-arm64");
    expect(within(hero()).getByRole("link", { name: "Have an Intel Mac? Get the Intel version" })).toHaveAttribute("href", "/downloads/mac-x64");
  });

  it("lists every build of every system with its size, and install steps under each", () => {
    visitFrom("windows");

    const downloads = screen.getAllByRole("link", { name: /^Download for (Windows|macOS|Linux):/ });
    expect(downloads.map((link) => link.getAttribute("href"))).toEqual(DESKTOP_RELEASE.files.map(downloadPath));
    expect(within(card("Windows")).getByRole("link", { name: "Download for Windows: Installer, For Windows 10 and 11, 116.3 MB" })).toBeInTheDocument();
    for (const system of ["Windows", "macOS", "Linux"] as const) {
      expect(within(steps(system)).getByText("How to install")).toBeInTheDocument();
      expect(within(steps(system)).getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
    }
    expect(within(steps("macOS")).getByText(/click Open Anyway next to BotDesk/)).toBeInTheDocument();
    expect(within(steps("Linux")).getByText("libfuse2")).toBeInTheDocument();
    expect(screen.getByText("Version 0.1.0, released 8 December 2026.", { exact: false })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Release notes" })).toHaveAttribute("href", DESKTOP_RELEASE.notesUrl);
  });

  it("opens and closes a system's install steps", async () => {
    const { user } = visitFrom("windows");

    await user.click(within(card("Linux")).getByText("How to install"));
    expect(steps("Linux")).toHaveAttribute("open");

    await user.click(within(card("Windows")).getByText("How to install"));
    expect(steps("Windows")).not.toHaveAttribute("open");
  });

  it("opens the install steps of the system the address points at", () => {
    window.location.hash = "#linux";
    visitFrom("windows");

    expect(steps("Linux")).toHaveAttribute("open");
  });

  it("tells a phone visitor the app is for computers, and still shows every download", () => {
    visitFrom("android");

    expect(within(hero()).queryByRole("link", { name: /^Download for/ })).not.toBeInTheDocument();
    expect(within(hero()).getByRole("link", { name: "See every download" })).toHaveAttribute("href", "#systems");
    expect(within(hero()).getByText("The desktop app is for computers. Open this page on yours to download it.")).toBeInTheDocument();
    expect(screen.queryByText("This computer")).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /^Download for (Windows|macOS|Linux):/ })).toHaveLength(5);
    for (const system of ["Windows", "macOS", "Linux"] as const) expect(steps(system)).not.toHaveAttribute("open");
  });

  it("sends everyone to GitHub's releases page when GitHub couldn't be reached", () => {
    visitFrom("windows", null as never);

    expect(within(hero()).getByRole("link", { name: "Get BotDesk on GitHub" })).toHaveAttribute("href", LINKS.releases);
    const builds = screen.getAllByRole("link", { name: /^Download for (Windows|macOS|Linux):/ });
    expect(builds).toHaveLength(5);
    for (const link of builds) expect(link).toHaveAttribute("href", LINKS.releases);
    expect(screen.getByText("Each download opens the releases page on GitHub.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Release notes" })).not.toBeInTheDocument();
  });

  it("says what the app is, the other ways to use BotDesk, and where to get help", () => {
    visitFrom("windows");

    const about = screen.getByRole("region", { name: "About the app" });
    for (const fact of ["It opens your BotDesk", "Your bots keep working", "Free, like the rest of BotDesk"]) {
      expect(within(about).getByText(fact)).toBeInTheDocument();
    }

    const ways = screen.getByRole("region", { name: "More ways to use BotDesk" });
    expect(within(ways).getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent)).toEqual([
      "In your browser",
      "On your desktop",
      "On your own server",
      "On your phone",
    ]);
    expect(within(ways).getByRole("link", { name: "Open BotDesk" })).toHaveAttribute("href", LINKS.signIn);
    expect(within(ways).getByRole("link", { name: "Read the self-hosting guide" })).toHaveAttribute("href", LINKS.selfHosting);
    expect(within(ways).getByRole("link", { name: "Build the desktop app for it" })).toHaveAttribute("href", LINKS.desktopOwnServer);
    expect(within(ways).getByText("A phone app comes later.")).toBeInTheDocument();

    const help = screen.getByRole("navigation", { name: "Releases and help" });
    expect(within(help).getByRole("link", { name: "All releases on GitHub" })).toHaveAttribute("href", LINKS.releases);
    expect(within(help).getByRole("link", { name: "Report a problem" })).toHaveAttribute("href", LINKS.issues);
  });
});
