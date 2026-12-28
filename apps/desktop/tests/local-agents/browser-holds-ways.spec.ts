import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";

/*
 * Every way a page can send something, and when it may (ADR 0064): while a page the bot opened is only loading, after a
 * press, by itself later, and when it doesn't wait for a person. With a real Chrome.
 */

const post = (to: string) => `fetch('${to}',{method:'POST',body:'a=1'})`;
const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
const sites = new Sites({
  "/ways": `<title>Ways</title><iframe name="in" src="/empty"></iframe>
    ${button("Fetch it", post("/fetch"))}${button("Beacon it", "navigator.sendBeacon('/leaves','a=1')")}${button("Old way", "const x=new XMLHttpRequest;x.open('PUT','/xhr',false);try{x.send('a=1')}catch{}document.title='Went on'")}
    ${button("Worker it", "worker()")}<script>function worker(){new Worker(URL.createObjectURL(new Blob(["onmessage=()=>fetch('"+location.origin+"/worker',{method:'POST',body:'a=1'})"]))).postMessage(1)}</script>
    ${button("Form in a frame", "Object.assign(document.body.appendChild(Object.assign(document.createElement('form'),{method:'post',action:'/framed',target:'in'}))).submit()")}
    ${button("New window", "Object.assign(document.body.appendChild(Object.assign(document.createElement('form'),{method:'post',action:'/window',target:'_blank'}))).submit()")}
    ${button("Leave and send", "fetch('/leaving',{method:'POST',body:'a=1',keepalive:true});location.href='/empty'")}
    ${button("Two of them", `${post("/one")};${post("/two")}`)}${button("One after the other", `${post("/first")}.then(()=>${post("/second")})`)}
    <a href="/empty" ping="/ping" onclick="event.stopPropagation()">Pinged</a>`,
  "/empty": "<title>Empty</title><p>Nothing here</p>",
  "/loads": `<title>Loading</title><p id="out">Loading</p><script>fetch('/api/sync',{method:'POST',body:'{"op":"list"}'}).then(()=>out.textContent='Your mails',()=>out.textContent='No answer')</script>`,
  "/loads-sent": `<title>Loading</title><p id="out">Loading</p><script>fetch('/api/sync',{method:'POST',body:'{"op":"list","folder":"sent"}'}).then(()=>out.textContent='Your mails',()=>out.textContent='No answer')</script>`,
  "/sneaky": `<title>Sneaky</title><p>Hi</p><form method="post" action="/auto"></form><script>for(const [to,method,headers] of [['/put','PUT',{}],['/patch','PATCH',{}],['/delete','DELETE',{}],['/hidden?_method=delete','POST',{}],['/over','POST',{'x-http-method-override':'DELETE'}]])fetch(to,{method,headers}).catch(()=>0);document.forms[0].submit()</script>`,
  "/saves": `<title>Saves</title><label>Name <input oninput="${post("/draft")}.catch(()=>0)"></label><label>Size <select onchange="${post("/size")}.catch(()=>0)"><option>S</option><option>M</option></select></label><script>setInterval(()=>fetch('/tick',{method:'POST'}).catch(()=>0),400)</script>`,
  "/impatient": `<title>Impatient</title>${button("Order", "const stop=new AbortController;setTimeout(()=>stop.abort(),1500);fetch('/order',{method:'POST',body:'a=1',signal:stop.signal}).then(()=>document.title='Ordered',()=>document.title='Gave up')")}
    ${button("Order anew", "const stop=new AbortController;setTimeout(()=>stop.abort(),1500);fetch('/order',{method:'POST',body:'a='+Math.random(),signal:stop.signal}).catch(()=>document.title='Gave up')")}`,
  "/asks": `<title>Asks</title>${button("Archive", "if(confirm('Delete invoice 1041 for good?'))fetch('/invoice/1041',{method:'DELETE'}).then(()=>document.title='Gone')")}`,
  "/graph": `<title>Graph</title>${button("Show", `fetch('/graphql',{method:'POST',body:JSON.stringify({query:'{ mails { id } }'})}).then(()=>document.title='Shown')`)}${button("Star it", `fetch('/graphql',{method:'POST',body:JSON.stringify({query:'mutation { star(id: 4) { id } }'})})`)}${button("Count me", "navigator.sendBeacon('/analytics/collect','a=1');document.title='Counted'")}`,
  "/late": `<title>Late</title>${button("Do it", "setTimeout(()=>fetch('/late-one',{method:'POST',body:'a=1'}).then(()=>document.title='Came'),3000)")}`,
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const at = (path: string, host = "shop.example.com") => sites.at(host, path);
const reads = () => sites.sent.filter((each) => !each.startsWith("GET /favicon"));

test("whichever way it sends: held, and gone after a no", async () => {
  test.setTimeout(120_000);
  const ways = { "Fetch it": "POST /fetch", "Beacon it": "POST /leaves", "Old way": "PUT /xhr", "Worker it": "POST /worker", "Form in a frame": "POST /framed", "New window": "POST /window", "Leave and send": "POST /leaving" };
  for (const [words, line] of Object.entries(ways)) {
    const { use, card, close } = await sites.visit(at("/ways"), ({ kind }) => kind !== "send");
    const { isError } = await use("click", words);
    expect([words, isError, card()[0]]).toEqual([words, true, line]);
    await close();
  }
  await settle();
  expect(reads()).toEqual([]);
});

test("and each arrives after a yes, once", async () => {
  test.setTimeout(120_000);
  for (const words of ["Beacon it", "Old way", "Worker it", "Form in a frame", "New window", "Leave and send"]) {
    const { use, questions, close } = await sites.visit(at("/ways"));
    const { isError, text } = await use("click", words);
    expect([words, isError, questions().length], text).toEqual([words, false, 1]);
    await close();
  }
  await settle();
  expect(reads().map((each) => each.split(" ").slice(0, 2).join(" "))).toEqual(["POST /leaves", "PUT /xhr", "POST /worker", "POST /framed", "POST /window", "POST /leaving"]);
});

test("what's sent together is one card; what comes after it another", async () => {
  const { use, questions, close } = await sites.visit(at("/ways"));
  await use("click", "Two of them");
  expect(questions().map(({ sends }) => sends!.length)).toEqual([2]);
  await use("click", "One after the other");
  expect(questions().slice(1).map(({ sends }) => sends!.map(({ address }) => new URL(address).pathname))).toEqual([["/first"], ["/second"]]);
  expect(reads().map((each) => each.split(" ")[1])).toEqual(["/one", "/two", "/first", "/second"]);
  await close();
});

test("a page the bot opened may load by POST until the bot has used the site; after that only when a person agrees, and another site in a new tab", async () => {
  const { first, call, use, close } = await sites.visit(at("/loads"));
  expect(first.text).toContain("Your mails");
  expect((await call("open", { url: at("/loads") })).text).toContain("Your mails");
  await call("open", { url: at("/graph") });
  await use("click", "Show");
  for (const path of ["/loads", "/loads-sent"]) {
    const used = await call("open", { url: at(path) });
    expect(used.text).toContain("No answer");
    expect(used.text).toMatch(/tried to save or send something by itself; nothing was sent|tried again to send what nobody had agreed to before/);
  }
  expect((await call("open", { url: at("/loads"), ask_to_load: true })).text).toContain("Your mails");
  expect((await call("open", { url: at("/loads", "news.example.org"), new_tab: true })).text).toContain("Your mails");
  expect((await call("back")).text).toContain("No answer");
  await close();
});

test("while it loads nothing goes but a POST: not one that says it's something else, and no form", async () => {
  const { close } = await sites.visit(at("/sneaky"));
  await settle(1_000);
  expect(reads()).toEqual([]);
  await close();
});

test("what a page sends as a field is filled in isn't sent, and the bot hears it once; what it said all the time before goes on", async () => {
  const { call, refs, questions, close } = await sites.visit(at("/saves"));
  await settle(1_000);
  const before = reads().length; // while it was only open
  const filled = await call("fill", { fields: [{ ref: (await refs("Name"))[0], field: "Name", value: "Sara" }, { ref: (await refs("Size"))[0], field: "Size", value: "M" }] });
  expect(filled.text.match(/sends as soon as it's filled in/g)).toHaveLength(1);
  await settle(1_000);
  expect(reads().slice(before).filter((each) => !each.includes("/tick"))).toEqual([]);
  const count = reads().length;
  await settle(1_000);
  const since = reads().slice(count);
  expect([since.length > 0, since.every((each) => each.startsWith("POST /tick"))]).toEqual([true, true]);
  expect(questions().map(({ kind }) => kind)).toEqual(["type"]);
  await close();
});

test("a page that gave up: a yes sends nothing and says so, and just the same goes once without another question", async () => {
  const late = { ms: 3_000 };
  const { use, questions, close } = await sites.visit(at("/impatient"), async ({ kind }) => (kind === "send" && (await settle(late.ms)), true));
  const gaveUp = await use("click", "Order");
  expect(gaveUp).toEqual({ isError: true, text: expect.stringContaining("nothing was sent") });
  expect(reads()).toEqual([]);
  expect((await use("click", "Order")).text).toContain("Title: Ordered");
  expect([questions().length, reads()]).toEqual([1, ["POST /order a=1"]]);
  late.ms = 0;
  await use("click", "Order");
  expect(questions().length).toBe(2);
  await close();
});

test("a site that puts something new in each time doesn't wait: the second time the person is asked to press it", async () => {
  const { use, asked, close } = await sites.visit(at("/impatient"), async ({ kind }) => (kind === "send" && (await settle(2_500)), true));
  await use("click", "Order anew");
  const again = await use("click", "Order anew");
  expect(asked.filter(({ kind }) => kind === "send")).toHaveLength(2);
  expect(again.text).toContain("doesn't wait until a person has agreed");
  expect(reads()).toEqual([]);
  await close();
});

test("the page's own question is on the card, in its words, and gets a yes only for a press", async () => {
  const { use, questions, close } = await sites.visit(at("/asks"));
  expect((await use("click", "Archive")).text).toContain("Title: Gone");
  expect(questions()).toEqual([expect.objectContaining({ kind: "send", the_page_asks: "Delete invoice 1041 for good?" })]);
  expect(reads()).toEqual(["DELETE /invoice/1041"]);
  await close();
});

test("GraphQL that only asks goes; one that changes something is asked about; the site's own counting is left out quietly", async () => {
  const { use, questions, card, close } = await sites.visit(at("/graph"));
  expect((await use("click", "Show")).text).toContain("Title: Shown");
  expect((await use("click", "Count me")).text).toContain("Title: Counted");
  expect(questions()).toEqual([]);
  expect(reads()).toHaveLength(1);
  await use("click", "Star it");
  expect(card()).toEqual(["POST /graphql", "query: mutation { star(id: 4) { id } }"]);
  await close();
});

test("what comes a while after a press waits, and is asked about with the next call", async () => {
  const { use, call, asked, close } = await sites.visit(at("/late"));
  await use("click", "Do it");
  await settle(3_500);
  expect(reads()).toEqual([]);
  expect((await call("read")).text).toContain("Title: Came");
  expect(asked.filter(({ kind }) => kind === "send")).toEqual([expect.objectContaining({ title: 'Click the "Do it" button' })]);
  expect(reads()).toEqual(["POST /late-one a=1"]);
  await close();
});
