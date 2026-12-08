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
  signUp: "/sign-up",
  signIn: "/sign-in",
  terms: "/terms",
  privacy: "/privacy",
  /** The maintainers' published contact (the same one SECURITY.md gives). */
  contactEmail: "alihassan.coder@gmail.com",
} as const;
