/* Where the parts of the app run while the journeys use it: their own ports, away from `pnpm dev`. */
export const WEB_URL = "http://localhost:3300";
export const API_URL = "http://localhost:8300";
export const STAND_IN_AI_URL = "http://127.0.0.1:8399";
/** Where the site gets the `botdesk` command: this branch's, in place of the newest release's (COMMAND_ARCHIVE_URL). */
export const COMMAND_ARCHIVE_URL = "http://127.0.0.1:8398/botdesk-command.tgz";
