/*
 * Stands in for the BotDesk app (browser-keeper.spec.ts): it opens a page in a browser of its own and holds what the page
 * sends, until the test ends it. Arguments: Chrome, a folder for its profile, the page's address.
 */
const { Chrome } = require("../../../dist/local-agents/browser/chrome.js");

async function main([program, profile, address]) {
  const chrome = await Chrome.start(program, profile, { headless: true });
  chrome.onNew({
    takesTab: () => false,
    meets: () => undefined,
    claims: () => 1,
    takesRequest: (paused) => {
      if (paused.request.method === "GET") void chrome.goes(paused);
      else process.stdout.write("held\n");
    },
  });
  process.stdout.write(`browser ${chrome.pid}\n`);
  const { targetId } = await chrome.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await chrome.send("Target.attachToTarget", { targetId, flatten: true });
  await chrome.send("Page.navigate", { url: address }, sessionId);
  process.stdin.on("data", (word) => {
    if (String(word).startsWith("crash")) process.abort();
    if (String(word).startsWith("close")) void chrome.close().then(() => process.exit(0));
  });
}

void main(process.argv.slice(2));
