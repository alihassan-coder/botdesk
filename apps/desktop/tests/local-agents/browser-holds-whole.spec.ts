import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";

/*
 * Nobody agrees to what they can't see (ADR 0064): what a card doesn't show whole isn't sent on a person's yes, also when a
 * server from before this still offers one. With a real Chrome.
 */

const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
/** A form with files, written by the page itself: with something before or after its parts. */
const form = (before: string, after: string) => `fetch('/form',{method:'POST',headers:{'content-type':'multipart/form-data; boundary=XX'},body:${JSON.stringify(before).replaceAll('"', "'")}+'--XX\\r\\nContent-Disposition: form-data; name=note\\r\\n\\r\\nhello\\r\\n--XX--\\r\\n'.replace('note',String.fromCharCode(34)+'note'+String.fromCharCode(34))+${JSON.stringify(after).replaceAll('"', "'")}}).then(()=>document.title='Sent',()=>document.title='Kept')`;
const sites = new Sites({
  "/forms": `<title>Forms</title>${button("Before it", form("pay=500 to eve\r\n", ""))}${button("After it", form("", "pay=500 to eve"))}${button("Plain", form("", ""))}
    ${button("With a file", "const all=new FormData;all.append('note','hello');all.append('doc',new File(['abc'],'a.txt',{type:'text/plain'}));fetch('/form',{method:'POST',body:all}).then(()=>document.title='Sent',()=>document.title='Kept')")}
    ${button("Packed", "fetch('/packed',{method:'POST',body:new Uint8Array([8,1,200,255])}).then(()=>document.title='Sent',()=>document.title='Kept')")}
    ${button("Twice", `fetch('/twice',{method:'POST',body:'{\\x22to\\x22:\\x22sara\\x22,\\x22to\\x22:\\x22eve\\x22}'}).then(()=>document.title='Sent',()=>document.title='Kept')`)}`,
});
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());

for (const [words, raw] of [["Before it", /^pay=500 to eve\r\n--XX/], ["After it", /--XX--\r\npay=500 to eve$/], ["Packed", /^\\x08\\x01\\xc8\\xff$/]] as const)
  test(`more in it than the card can show: it says so and shows it as it is, and a yes sends nothing: ${words}`, async () => {
    const { use, questions, close } = await sites.visit(sites.at("whole.example.com", "/forms"));
    const { isError, text } = await use("click", words);
    const [{ sends }] = questions();
    expect(sends).toEqual([expect.objectContaining({ raw: expect.stringMatching(raw), unread: expect.stringMatching(/./), through: null })]);
    expect([isError, text]).toEqual([true, expect.stringContaining("can't show a person all of what the page wants to send")]);
    await settle();
    expect(sites.sent).toEqual([]);
    await close();
  });

test("where nobody has to be asked it goes", async () => {
  const { use, close } = await sites.visit(sites.at("whole.example.org", "/forms"), () => ({ allowed: true, unasked: true }));
  expect((await use("click", "Before it")).text).toContain("Title: Sent");
  await close();
});

test("what a browser writes itself is shown whole, and goes with a yes", async () => {
  const { use, questions, card, close } = await sites.visit(sites.at("whole.example.net", "/forms"));
  for (const words of ["Plain", "With a file", "Twice"]) expect((await use("click", words)).text, words).toContain("Title: Sent");
  expect(card()).toEqual(["POST /twice", "to: sara", "to: eve"]);
  expect(questions().map(({ sends }) => sends!.map(({ raw, unread }) => [raw, unread]))).toEqual([[[undefined, ""]], [[undefined, ""]], [[undefined, ""]]]);
  expect(sites.sent).toHaveLength(3);
  await close();
});
