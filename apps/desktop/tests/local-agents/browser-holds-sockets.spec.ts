import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";

/* What a page says over an open line waits for a person like everything else it sends (ADR 0064). With a real Chrome. */

const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
/** A page with a line that's open, and a way around the script that stands in between. */
const line = (more: string) => `<title>Line</title><p id="said"></p><script>
  const line = new WebSocket('ws://' + location.host + '/line');
  line.onopen = () => { line.send('hello'); setInterval(() => line.send('ping'), 300); said.textContent = 'open' };
  line.onmessage = ({ data }) => { if (data !== 'got ping') said.textContent = data }; line.onclose = () => said.textContent = 'closed';</script>${more}`;
const order = (total: string) => `line.send(JSON.stringify({ type: 'order', total: '${total}' }))`;
const sites = new Sites({
  "/shop": line(`${button("Order", order("51.25").replaceAll('"', "'"))}${button("Three", "for (const text of ['one', 'two', 'three']) line.send(text)")}${button("Bytes", "const bytes = new Uint8Array([104, 105]); line.send(bytes); bytes[0] = 72")}${button("Blob", "line.send(new Blob(['from a blob']))")}`),
  "/talks": line(`<button type="button" onclick="document.title='Pressed'">Show</button><script>setInterval(() => line.send('typing…'), 400)</script>`),
  "/watches": line("<script>setInterval(() => line.readyState === 1 && line.send('looking at this'), 400)</script>"),
  "/more": line(button("Go on", "let at = 0; line.addEventListener('message', ({ data }) => data.startsWith('got no.') && line.send('no. ' + ++at)); line.send('no. ' + ++at)")),
  "/part.js": "importScripts('/line.js')",
  "/line.js": "const line = new WebSocket('ws://' + location.host + '/line'); line.onopen = () => line.send('imported')",
  "/module.js": "import { said } from './said.js'; const line = new WebSocket('ws://' + location.host + '/line'); line.onopen = () => line.send(said)",
  "/said.js": "export const said = 'module'",
  "/around": line(`<iframe srcdoc="<p>Inside</p>" id="inside"></iframe><iframe name="other"></iframe>
    ${button("Fresh frame", "const fresh = document.createElement('iframe'); document.body.append(fresh); fresh.contentWindow.WebSocket.prototype.send.call(line, 'fresh')")}
    ${button("Other frame", "inside.contentWindow.WebSocket.prototype.send.call(line, 'srcdoc')")}
    ${button("Window", "window.open('about:blank').WebSocket.prototype.send.call(line, 'window')")}${button("Document", "document.open('about:blank', 'another', '').WebSocket.prototype.send.call(line, 'document')")}
    ${button("Own worker", "worker()")}${button("Worker of a worker", "nested()")}${button("Shared worker", "shared()")}
    ${button("Imported", "new Worker('/part.js')")}${button("Module", "new Worker('/module.js', { type: 'module' })")}${button("Tampered", "tampered()")}<script>
    const opens = "const line=new WebSocket('ws://" + location.host + "/line');line.onopen=()=>line.send('WHAT')";
    const from = (code) => URL.createObjectURL(new Blob([code]));
    const worker = () => new Worker(from(opens.replace('WHAT', 'worker')));
    const nested = () => new Worker(from("new Worker(URL.createObjectURL(new Blob([" + JSON.stringify(opens.replace('WHAT', 'nested')) + "])))"));
    const shared = () => new SharedWorker(from(opens.replace('WHAT', 'shared')));
    const tampered = () => {
      Reflect.apply = Function.prototype.call = Function.prototype.apply = () => { throw 'mine'; };
      Object.defineProperty(WebSocket, Symbol.hasInstance, { value: () => false });
      Object.defineProperty(Object.getPrototypeOf(Uint8Array.prototype), 'length', { get: () => 1 });
      Map.prototype.set = Map.prototype.get = () => undefined; globalThis.btoa = () => 'aGk='; String.fromCharCode = () => 'h'; console.debug = () => {};
      line.send(new Uint8Array([98, 97, 100]));
    };</script>`),
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const at = (path: string) => sites.at("shop.example.com", path);
/** What arrived, but for what keeps the line open. */
const said = () => sites.sent.filter((each) => !/ ping$/.test(each)).map((each) => each.replace("MESSAGE /line ", ""));

test("a message waits for a yes, and goes as it was shown; what keeps the line open goes on", async () => {
  const before: string[][] = [];
  let pings = 0;
  const { use, call, card, asked, close } = await sites.visit(at("/shop"), async ({ kind }) => {
    if (kind !== "send") return true;
    pings = sites.sent.length;
    await settle(900);
    before.push(said());
    return true;
  });
  await settle();
  expect(said()).toEqual(["hello"]); // while it only loaded
  expect((await use("click", "Order")).text).toContain('got {"type":"order","total":"51.25"}');
  expect([before, card()]).toEqual([[["hello"]], ["MESSAGE /line", "total: 51.25", "type: order"]]);
  expect(said()).toEqual(["hello", '{"type":"order","total":"51.25"}']);
  expect(sites.sent.length).toBeGreaterThan(pings + 2);
  await use("click", "Three");
  expect(asked.at(-1)!.sends!.map(({ fields }) => fields[0].value)).toEqual(["one", "two", "three"]);
  expect(said().slice(2)).toEqual(["one", "two", "three"]);
  await use("click", "Bytes");
  await use("click", "Blob");
  expect(said().slice(5)).toEqual(["hi", "from a blob"]);
  expect((await call("read")).text).toContain("got from a blob");
  await close();
});

test("a no: it never arrives, and the line goes on", async () => {
  let yes = false;
  const { use, close } = await sites.visit(at("/shop"), ({ kind }) => kind !== "send" || yes);
  expect((await use("click", "Order")).isError).toBe(true);
  yes = true;
  await use("click", "Three");
  await settle();
  expect(said()).toEqual(["hello", "one", "two", "three"]);
  await close();
});

test("a line that closed meanwhile: a yes sends nothing, and says so", async () => {
  const { use, close } = await sites.visit(at("/shop"), async ({ kind }) => {
    if (kind === "send") for (const each of sites.lines) each.destroy();
    await settle(kind === "send" ? 500 : 0);
    return true;
  });
  expect(await use("click", "Order")).toEqual({ isError: true, text: expect.stringContaining("nothing was sent") });
  expect(said()).toEqual(["hello"]);
  await close();
});

test("a page that goes on and on: a person is asked five times for one press, and no more", async () => {
  const { use, questions, close } = await sites.visit(at("/more"));
  const shown = await use("click", "Go on");
  expect(questions()).toHaveLength(5);
  expect(shown.text).toContain("nothing was sent");
  const before = said();
  await settle(900);
  expect([before, said()]).toEqual([["hello", "1", "2", "3", "4", "5"].map((each) => each.replace(/^\d$/, "no. $&")), before]);
  await close();
});

test("what a page said all the time before the bot did anything there goes on; what one says by itself since then isn't sent, and the bot hears that once", async () => {
  const { use, call, questions, close } = await sites.visit(at("/talks"));
  await settle(1_000);
  expect(said().length).toBeGreaterThan(1); // while it only loaded
  expect((await use("click", "Show")).text).toContain("Title: Pressed");
  const then = said().length;
  await settle(900);
  expect(said().length).toBeGreaterThan(then);
  expect((await call("read")).text).not.toContain("nothing was sent");
  sites.sent.length = 0;
  const opened = (await call("open", { url: at("/watches") })).text;
  await settle(1_000);
  const heard = [opened, (await call("read")).text].filter((text) => text.includes("nothing was sent"));
  expect(heard).toHaveLength(1);
  await settle(900);
  expect((await call("read")).text).not.toContain("nothing was sent");
  expect([questions().filter(({ kind }) => kind === "send"), said()]).toEqual([[], ["hello"]]); // the first page had said that by itself, too
  await close();
});

for (const [words, what] of [["Fresh frame", "fresh"], ["Other frame", "srcdoc"], ["Window", "window"], ["Document", "document"], ["Own worker", "worker"], ["Worker of a worker", "nested"], ["Shared worker", "shared"], ["Imported", "imported"], ["Module", "module"], ["Tampered", "bad"]]) {
  test(`no way around it: ${words}`, async () => {
    const { use, call, card, close } = await sites.visit(at("/around"), ({ kind }) => kind !== "send");
    await settle();
    await use("click", words);
    await settle();
    await call("read");
    expect([said(), card()]).toEqual([["hello"], ["MESSAGE /line", `Text: ${what}`]]);
    await close();
  });
}
