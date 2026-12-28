import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";
import type { Again } from "../../src/local-agents/browser/again";
import { Holds } from "../../src/local-agents/browser/holds";

/*
 * The tabs the person opened themself beside the bot's (ADR 0064), with a real Chrome: for as long as a bot works on a
 * site they hold what they send, too, but for what the person really pressed there.
 */

const button = (words: string, top: number, does: string) => `<button type="button" style="position:absolute;left:20px;top:${top}px;width:200px;height:40px" onclick="${does}">${words}</button>`;
const sends = (path: string, body = "a=1") => `fetch('${path}',{method:'POST',body:'${body}'}).catch(()=>0)`;
const sites = new Sites({
  // Tells the site's other tabs what to do: any of them may send it.
  "/pair": `<title>Pair</title>${button("Tell the others", 20, "others.postMessage('/through')")}${button("Tell them later", 80, "setTimeout(()=>others.postMessage('/late'),200)")}${button("Save", 140, sends("/save"))}
    <input aria-label="Name" style="position:absolute;left:20px;top:200px;width:200px;height:40px"><script>const others=new BroadcastChannel('all');others.onmessage=({data})=>fetch(data,{method:'POST',body:JSON.stringify({note:document.querySelector('input').value})}).catch(()=>0)</script>`,
  // Says all the time that it's there.
  "/there": `<title>There</title><p>Here</p><script>setInterval(()=>${sends("/here")},300)</script>`,
  "/loads": `<title>Loading</title><p id="out">Loading</p><script>fetch('/api/sync',{method:'POST',body:'{"op":"list"}'}).then(()=>out.textContent='Your mails',()=>out.textContent='No answer')</script>`,
});
let holds: Holds;
const asked: Again[] = [];
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
  holds = new Holds(sites.chrome, null, async (question) => (asked.push(question), await settle(1_100), "send")); // one for the whole browser, as in the app
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());

/** A tab as the person opens one: not through any tab of the bot's. */
async function theirTab(url: string) {
  const { chrome } = sites;
  const { targetId } = await chrome.send("Target.createTarget", { url, background: true });
  const { sessionId } = await chrome.send("Target.attachToTarget", { targetId, flatten: true });
  const send = (method: string, params: Record<string, unknown> = {}) => chrome.send(method, params, String(sessionId));
  await settle();
  return {
    send,
    press: async (top: number) => {
      for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", { type, x: 100, y: top + 20, button: "left", clickCount: 1 });
    },
    says: async () => ((await send("Runtime.evaluate", { expression: "document.body.innerText", returnByValue: true })) as { result: { value: string } }).result.value,
    close: () => chrome.send("Target.closeTarget", { targetId }),
  };
}
const at = (host: string, path: string) => sites.at(host, path);

test("the bot's press doesn't go out through a tab the person opened: it's on the card, and gone after a no", async () => {
  let isAllowed = false;
  const theirs = await theirTab(at("www.example.com", "/pair"));
  await theirs.press(200);
  await theirs.send("Input.insertText", { text: "Bright Star" });
  const { use, questions, card, close } = await sites.visit(at("www.example.com", "/pair"), ({ kind }) => kind !== "send" || isAllowed, { holds });
  expect((await use("click", "Tell the others")).text).toContain("It wasn't sent");
  expect(card()).toEqual(["POST /through", "note: (typed)"]); // nor does what they typed there leave the app
  await settle();
  expect(sites.sent).toEqual([]);
  isAllowed = true;
  await use("click", "Tell them later");
  expect(questions().filter(({ kind }) => kind === "send")).toHaveLength(2);
  expect(sites.sent).toEqual(['POST /late {"note":"Bright Star"}']);
  await close();
  await theirs.close();
});

test("what the person really presses in their own tab goes, also while the bot works on that site", async () => {
  const theirs = await theirTab(at("press.example.org", "/pair"));
  const { call, refs, close } = await sites.visit(at("press.example.org", "/pair"), undefined, { holds });
  await call("type", { ref: (await refs("Name"))[0], field: "Name", text: "Ada" });
  await settle(3_200);
  await theirs.press(140);
  await expect.poll(() => sites.sent).toEqual(["POST /save a=1"]);
  expect(asked).toEqual([]);
  await close();
  await theirs.close();
});

test("what a tab of theirs says by itself doesn't go, and after a no they're asked about what they press", async () => {
  const theirs = await theirTab(at("www.example.org", "/pair"));
  const { tab, use, close } = await sites.visit(at("www.example.org", "/pair"), ({ kind }) => kind !== "send", { holds });
  await use("click", "Tell the others");
  sites.sent.length = 0;
  await settle(3_200);
  await tab["send"]("Runtime.evaluate", { expression: "others.postMessage('/by-itself')" });
  await settle();
  expect(sites.sent).toEqual([]);
  await theirs.press(140);
  await expect.poll(() => sites.sent).toEqual(["POST /save a=1"]);
  expect(asked.map(({ before, sends: its }) => [before, its.length])).toEqual([["site", 1]]);
  await close();
  await theirs.close();
});

test("a tab of theirs that says all the time that it's there goes on with that, and a page they open there loads", async () => {
  test.setTimeout(60_000);
  const there = await theirTab(at("www.example.net", "/there"));
  await settle(16_000); // long enough after they opened it that it's the page's own doing
  const { use, questions, close } = await sites.visit(at("www.example.net", "/pair"), ({ kind }) => kind !== "send", { holds });
  await use("click", "Tell them later");
  sites.sent.length = 0;
  await settle(1_500);
  expect(sites.sent.length).toBeGreaterThan(2);
  expect(new Set(sites.sent)).toEqual(new Set(["POST /here a=1"]));
  expect(questions().filter(({ kind }) => kind === "send")).toEqual([]);
  await settle(2_000);
  const loads = await theirTab(at("www.example.net", "/loads"));
  await expect.poll(() => loads.says()).toContain("Your mails");
  await close();
  for (const each of [there, loads]) await each.close();
});
