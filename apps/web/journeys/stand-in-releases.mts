/*
 * A stand-in for GitHub's releases, for the journeys: the `botdesk` command as it's packed here (`pnpm --filter
 * @botdesk/desktop pack:command`), at an address, since npx gets a program from one otherwise than from a file.
 *
 *   node journeys/stand-in-releases.mts <port> <archive>
 */
import { createReadStream, statSync } from "node:fs";
import { createServer } from "node:http";

const [port, archive] = process.argv.slice(2);
const { size } = statSync(archive); // not packed: said at once, not in the middle of a journey

createServer((_, response) => createReadStream(archive).pipe(response.writeHead(200, { "content-type": "application/octet-stream", "content-length": size }))).listen(Number(port), "127.0.0.1");
