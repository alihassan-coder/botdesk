/** Where the landing page's links go. Everything outside the app lives in the GitHub repository. */
const REPO = "https://github.com/alihassan-coder/botdesk";

export const LINKS = {
  github: REPO,
  docs: `${REPO}/blob/main/docs/README.md`,
  selfHosting: `${REPO}/blob/main/docs/self-hosting/README.md`,
  contributing: `${REPO}/blob/main/CONTRIBUTING.md`,
  security: `${REPO}/blob/main/SECURITY.md`,
  license: `${REPO}/blob/main/LICENSE`,
  issues: `${REPO}/issues`,
  /** Every desktop release, with its notes and installers. */
  releases: `${REPO}/releases`,
  /** Building the desktop app for your own server. */
  desktopOwnServer: `${REPO}/blob/main/apps/desktop/README.md#your-own-server`,
  downloads: "/downloads",
  signUp: "/sign-up",
  signIn: "/sign-in",
  terms: "/terms",
  privacy: "/privacy",
  /** The maintainers' published contact (the same one SECURITY.md gives). */
  contactEmail: "alihassan.coder@gmail.com",
} as const;
