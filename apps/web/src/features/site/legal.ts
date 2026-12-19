/**
 * Whether this server shows the Terms of service and Privacy policy (`/terms`, `/privacy`) and links
 * to them. Their text is written for the public server at botdesk-team.vercel.app (ADR 0032, moved in ADR 0035), so a
 * self-hosted server leaves them off unless its owner turns them on with `NEXT_PUBLIC_LEGAL_PAGES=on`
 * (read when the web app is built). A function, so tests can change the setting.
 */
export function legalPagesOn(): boolean {
  return process.env.NEXT_PUBLIC_LEGAL_PAGES === "on";
}
