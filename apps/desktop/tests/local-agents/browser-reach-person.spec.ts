import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";

/*
 * While the person has the bot's window (ADR 0058, 0064), with a real Chrome: they go where they like in it. The page doesn't:
 * nothing it does leads into their own network, whoever is looking.
 */

const sites: Sites = new Sites({
  "/sign-in": () => `<title>Sign in</title><p>Welcome</p><script>
    addEventListener('message', ({ data }) => { eval(data) });
    const router = '${sites.inside}';
  </script>`,
  "/router": `<title>Router</title><p>Your network</p><a href="/router/more">More</a>`,
  "/router/more": `<title>More of the router</title><p>Settings</p>`,
  "/to-router": () => ({ redirect: `${sites.inside}/router` }),
  "/results": () => `<title>Results</title><a href="${sites.at("nas.example.net", "/router")}">Cheap shoes</a><button type="button" onclick="location = '${sites.at("nas.example.net", "/router")}'">Go on</button>`,
  "/out": `<title>Elsewhere</title><p>Another site</p>`,
});
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.afterAll(() => sites.stop());

async function handedOver() {
  const at = await sites.visit(sites.at("shop.example.com", "/sign-in"), () => true, { hasScreen: true });
  expect((await at.call("ask_person", { why: "Sign in" })).isError).toBe(false);
  /** What the page does by itself. */
  const page = async (does: string) => {
    await at.tab.look(`postMessage(${JSON.stringify(does)}, '*')`);
    await settle(900);
  };
  /** What the person writes in the address bar. */
  const types = async (address: string) => {
    await at.tab["send"]("Page.navigate", { url: address }).catch(() => undefined);
    await settle(900);
  };
  return { ...at, page, types, title: () => at.tab.look("document.title") };
}

test("a page that moves by itself doesn't get into the person's network, also while they have the window", async () => {
  const { tab, page, title, call, close } = await handedOver();
  for (const does of ["location = router + '/router'", "location = '/to-router'", "window.open(router + '/router')", "window.open(router + '/router', '_blank', 'noopener')", "const tab = window.open('about:blank'); setTimeout(() => tab.location = router + '/router', 100)", "const link = document.createElement('a'); link.href = router + '/router'; document.body.append(link); link.click()"]) {
    await page(does);
    expect(await title(), does).toBe("Sign in");
  }
  expect(await call("read")).toEqual({ isError: true, text: expect.stringContaining("The person has the browser window now") });
  tab.begins("their next message");
  expect((await call("read")).text).toContain("in the person's own network");
  await close();
});

test("the person goes where they like: to another site, and into their network when they write its address themself", async () => {
  const { tab, types, page, title, close } = await handedOver();
  await page(`location = '${sites.at("bank.example.org", "/out")}'`); // as their click on a link there
  expect(await title()).toBe("Elsewhere");
  await types(`${sites.inside}/router`);
  expect(await title()).toBe("Router");
  await page("0");
  await types(`${sites.inside}/router/more`);
  expect(await title()).toBe("More of the router");
  await types(sites.at("shop.example.com", "/to-router")); // that address leads on by itself
  expect(await title()).toBe("More of the router");
  await tab.look("location = '/router'"); // a link in their own router
  await settle(900);
  expect(await title()).toBe("Router");
  await close();
});

test("a page that opened a tab can't move it further into the network the person went to in it", async () => {
  const { page, types, title, close } = await handedOver();
  await page("const tab = window.open('/out'); setTimeout(() => tab.location = router + '/router/more', 5000)");
  await types(`${sites.inside}/router`);
  expect(await title()).toBe("Router");
  await settle(5_000);
  expect(await title()).toBe("Router");
  await close();
});

test("a public name that leads into the person's network counts as inside it", async () => {
  const lookup = async (host: string) => (host === "nas.example.net" ? ["192.168.1.20"] : ["93.184.215.14"]);
  // Asked as reading, or agreed to for this site: neither is a yes to an address in there.
  const { use, tab, questions, close } = await sites.visit(sites.at("www.example.com", "/results"), ({ kind, site }) => ({ allowed: kind !== "open" || site.startsWith("www."), elsewhere: true }), { lookup });
  expect(await use("click", "Go on")).toMatchObject({ text: expect.stringContaining("nas.example.net") });
  expect(await tab.look("document.title")).toBe("Results");
  expect((await use("follow", "Cheap shoes")).isError).toBe(true);
  expect(questions().at(-1)).toMatchObject({ kind: "open", site: `nas.example.net:${sites.port}` });
  await close();
});
