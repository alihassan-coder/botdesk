import { expect, test } from "@playwright/test";
import { isInside, understood, type Around, type Found, type Listed, type PageElement, type PageView, type Place } from "../../src/local-agents/browser/page";
import { browse, BrowserProblem, type BrowseAsk, type BrowserDriver, type Reach } from "../../src/local-agents/browser/tools";
import { isResults } from "../../src/local-agents/browser/results";
import { addressSoundsFinal, holdsAccountNumber, linkSoundsFinal, soundsFinal } from "../../src/local-agents/browser/words";

/* What the bots' browser does and asks (ADR 0058), with a pretend window. */

const SHOP = "https://shop.example.com/cart";
/** A form as the page describes it: how it's sent ("": the page doesn't say), where to, and by which button. */
const form = (method: string, more: Partial<NonNullable<PageElement["form"]>> = {}): PageElement["form"] => ({ method, to: SHOP, button: "", ...more });
const el = (ref: number, tag: string, name: string, more: Partial<PageElement> = {}): PageElement => ({ ref, tag, name, words: name, type: "", role: "", href: "", form: null, submits: false, searches: false, hints: "", digits: false, autocomplete: "", editable: false, ...more });

class PretendWindow implements BrowserDriver {
  url: string | null = SHOP;
  elements: PageElement[] = [
    el(1, "a", "Shoes", { href: "https://shop.example.com/shoes" }),
    el(2, "input", "Search the shop", { type: "search", searches: true, form: form("") }),
    el(3, "button", "Add to cart", { type: "button" }),
    el(4, "button", "Place order", { type: "button" }),
    el(5, "input", "Delivery note", { type: "text" }),
    el(6, "input", "Password", { type: "password" }),
    el(7, "input", "Number", { type: "text", autocomplete: "cc-number" }),
    el(8, "select", "Size"),
    el(9, "button", ""),
    el(10, "button", "Go on", { type: "submit", submits: true, form: form("post") }),
    el(11, "textarea", "Write a message"),
  ];
  blocked: Found["blocked"] = "";
  paying = false;
  /** Of all the fields on the page. */
  names = "";
  filled: Found["filled"] = [];
  row: string[] = [];
  says = ["Your cart"];
  /** Of the dropdown. */
  options = ["41", "42"];
  around = async (): Promise<Around> => ({ words: this.row.length > 0 ? this.row : this.says, more: false });
  did: string[] = [];
  reach: Reach | null = null;
  /** The document that's open: a new one with every page. */
  document = "1";
  place = (): Place | null => (this.url ? { document: this.document, address: this.url } : null);
  keepTo = (reach: Reach) => void (this.reach = reach);
  async view(): Promise<PageView> {
    return { url: this.url!, title: "Shop", text: "Your cart", elements: await this.list() };
  }
  list = async (): Promise<Listed[]> => this.elements.map((each) => ({ ...each, around: "" }));
  async open(url: string) {
    this.did.push(`open ${url}`);
    this.url = url;
    return this.view();
  }
  async follow(url: string) {
    this.did.push(`follow ${url}`);
    this.url = url;
    return this.view();
  }
  async inspect(ref: number): Promise<Found | null> {
    const element = this.elements.find((each) => each.ref === ref);
    if (!element) return null;
    const [about, along] = [{ ...element, ref: 0 }, this.filled.map(({ label, value }) => [label, value])].map((each) => JSON.stringify(each));
    return understood({ closed: { frame: false, part: false }, there: [], popup: null, beside: [], options: element.tag === "select" ? this.options : null, sendsAtOnce: false, ticked: null, element, x: ref * 10, y: 5, blocked: this.blocked, paying: this.paying, names: this.names, filled: this.filled, row: this.row, heading: "", isListed: this.row.length > 0, alike: { count: 1, nth: 1 }, about, along }, this.place()!);
  }
  async click({ element }: Found, yes: string) {
    this.did.push(`click ${element.ref}${yes ? " (yes)" : ""}`);
  }
  async type({ element }: Found, text: string, enter: boolean, yes: string) {
    this.did.push(`type ${element.ref} ${text}${enter ? " ⏎" : ""}${yes ? " (yes)" : ""}`);
  }
  async pick({ element }: Found, option: string, yes: string) {
    if (option !== "42") return ["41", "42"];
    this.did.push(`pick ${element.ref} ${option}${yes ? " (yes)" : ""}`);
    return null;
  }
  async back() {
    this.did.push("back");
  }
  settled = () => this.view();
  rests = async () => {};
  notice = async () => null;
  leadsInside = async (url: string) => isInside(url);
  picture = async () => "browser/page.png";
  async show() {
    this.did.push("show");
  }
}

function setUp(answer: (ask: BrowseAsk) => boolean | Promise<boolean> = () => true) {
  const window = new PretendWindow();
  const asked: BrowseAsk[] = [];
  const call = (name: string, args: Record<string, unknown> = {}) =>
    browse(window, async (ask) => (asked.push(ask), { allowed: await answer(ask) }), `browser__${name}`, args);
  return { window, asked, call };
}

test("it reads a page as text and numbers, and says what each number is", async () => {
  const { call, asked } = setUp();
  const { text, isError } = await call("open", { url: SHOP });
  expect(isError).toBe(false);
  expect(text).toContain("Your cart");
  expect(text).toContain('[1] link "Shoes" → https://shop.example.com/shoes');
  expect(text).toContain('[2] search box "Search the shop"');
  expect(text).toContain('[6] private field "Password"');
  expect(asked).toEqual([{ kind: "open", site: "shop.example.com", title: "Open shop.example.com", address: SHOP }]);
});

test("what it does is asked as what it is", async () => {
  const { window, asked, call } = setUp();
  await call("follow", { ref: 1 });
  window.url = SHOP;
  await call("search", { ref: 2, text: "boots" });
  await call("click", { ref: 3, what: 'the "Add to cart" button' });
  await call("choose", { ref: 8, field: "Size", option: "42" });
  await call("type", { ref: 5, field: "Delivery note", text: "Ring twice" });
  await call("click", { ref: 4, what: "Place order" }); // by its words
  await call("click", { ref: 10, what: "Go on" }); // it sends a form
  await call("click", { ref: 3, what: "Add to cart", final: true }); // the agent says so itself
  await call("type", { ref: 11, field: "Write a message", text: "Hi", enter: true }); // Enter sends
  expect(asked.map((ask) => ask.kind)).toEqual(["read", "search", "use", "use", "use", "final", "final", "final", "final"]);
  expect(asked[4]).toMatchObject({ title: 'Type into "Delivery note"', text: "Ring twice" }); // a person sees the words
  expect(window.did).toEqual(["follow https://shop.example.com/shoes", "type 2 boots ⏎", "click 3", "pick 8 42", "type 5 Ring twice", "click 4 (yes)", "click 10 (yes)", "click 3 (yes)", "type 11 Hi ⏎ (yes)"]);
});

test("only what the page says is a search is one; any other form that's sent is final, also one that doesn't say how", async () => {
  const kinds: [PageElement, "search" | "use" | "final"][] = [
    [el(1, "input", "Search", { type: "search", searches: true }), "search"], // outside a form
    [el(1, "input", "Search", { type: "text", searches: true, form: form("") }), "search"], // in role=search
    [el(1, "input", "Find", { type: "text", form: form("get") }), "search"], // sent as an address, and it says so
    [el(1, "input", "Amount", { type: "text", form: form("") }), "final"], // as in most React apps
    [el(1, "input", "Search", { type: "search", searches: true, form: form("post") }), "final"],
    [el(1, "input", "Amount", { type: "text", form: form("get", { button: "Pay" }) }), "final"],
    [el(1, "button", "Continue", { submits: true, form: form("") }), "final"],
    [el(1, "button", "Go", { submits: true, form: form("get") }), "use"],
    [el(1, "button", "Go", { submits: true, searches: true, form: form("") }), "use"],
    [el(1, "button", "More options", { type: "button", form: form("") }), "use"], // doesn't send it
    [el(1, "button", "Close", { words: "Close Delete account" }), "final"], // called something else than it reads
  ];
  for (const [element, kind] of kinds) {
    const { window, asked, call } = setUp();
    window.elements = [element];
    const box = element.tag === "input";
    const { isError } = await call(box ? "type" : "click", { ref: 1, [box ? "field" : "what"]: element.name, ...(box ? { text: "40", enter: true } : {}) });
    expect([asked.map((ask) => ask.kind), isError], JSON.stringify(element)).toEqual([[kind], false]);
    expect(window.did[0].endsWith("(yes)"), JSON.stringify(element)).toBe(kind === "final"); // what the page asks after it
  }
});

test("passwords, cards and codes are the person's to type, whoever would allow it", async () => {
  const { window, asked, call } = setUp();
  for (const [ref, field] of [[6, "Password"], [7, "Number"]] as const) {
    expect(await call("type", { ref, field, text: "x" })).toMatchObject({ isError: true, text: expect.stringContaining("for the person to fill in") });
  }
  window.elements = [el(1, "input", "Enter the 6-digit verification code", { type: "text" })];
  expect((await call("type", { ref: 1, field: "Enter the 6-digit verification code", text: "123456" })).isError).toBe(true);
  expect([...asked, ...window.did]).toEqual([]);
});

test("on a page about paying, any button may be the one that pays", async () => {
  const { window, asked, call } = setUp();
  window.elements = [el(1, "button", "Fortsett", { type: "button" }), el(2, "input", "Gift", { type: "checkbox" })];
  window.paying = true;
  await call("click", { ref: 1, what: "Fortsett" });
  await call("click", { ref: 2, what: "Gift" });
  expect(asked.map((ask) => ask.kind)).toEqual(["final", "use"]);
});

test("the person is asked in the window, and the agent told to stop there", async () => {
  const { window, asked, call } = setUp();
  expect((await call("ask_person", { why: "Sign in to the shop" })).text).toContain("finish your reply");
  expect((await call("ask_person")).isError).toBe(true);
  // Said once the window is there, with the site the window shows.
  expect([window.did, asked]).toEqual([["show"], [{ kind: "person", site: "shop.example.com", title: "Sign in to the shop", address: SHOP }]]);
});

test("a link is opened by its address, never clicked: a click on it could do anything", async () => {
  const { window, call } = setUp();
  await call("click", { ref: 1, what: "Shoes" });
  expect(window.did).toEqual(["follow https://shop.example.com/shoes"]);
});

test("a person's no is a no, and nothing happens", async () => {
  const { window, call } = setUp((ask) => ask.kind !== "final");
  expect(await call("click", { ref: 4, what: "Place order" })).toMatchObject({ isError: true });
  expect(window.did).toEqual([]);
});

test("nothing is done on a page that changed while a person decided", async () => {
  for (const change of [
    (window: PretendWindow) => (window.elements[3] = el(4, "button", "Delete account", { type: "button" })), // the number means something else now
    (window: PretendWindow) => (window.url = "https://evil.example.net/"),
    (window: PretendWindow) => (window.url = "https://shop.example.com/cart/2"), // another page of the same site that looks the same
    (window: PretendWindow) => (window.document = "2"), // loaded again
    (window: PretendWindow) => (window.elements[3] = el(4, "button", "Place order", { type: "submit", submits: true, form: form("post", { to: "https://evil.example.net/" }) })),
    (window: PretendWindow) => (window.elements = []),
    (window: PretendWindow) => (window.row = ["Invoice 1043", "Omar"]), // the same button in another row
    (window: PretendWindow) => (window.says = ["Your cart", "Total: $500"]),
  ]) {
    const world = setUp(() => (change(world.window), true));
    expect(await world.call("click", { ref: 4, what: "Place order" })).toMatchObject({ isError: true, text: expect.stringContaining("changed meanwhile") });
    expect(world.window.did).toEqual([]);
  }
});

test("the same button on a page that was drawn anew is still found, also when it's at another spot of the page", async () => {
  const world = setUp(() => {
    world.window.url = `${SHOP}#total`;
    world.window.elements = [el(1, "button", "Close", { type: "button" }), el(2, "button", "Place order", { type: "button" })];
    return true;
  });
  expect((await world.call("click", { ref: 4, what: "Place order" })).isError).toBe(false);
  expect(world.window.did).toEqual(["click 2 (yes)"]);
});

test("a card can't say something else than the button does", async () => {
  const { asked, call } = setUp();
  expect((await call("click", { ref: 4, what: "Add to cart" })).text).toContain('[4] reads "Place order"');
  expect((await call("click", { ref: 9, what: "the menu" })).text).toContain("has no words on it");
  expect(asked).toEqual([]);
});

test("mistakes are explained", async () => {
  const { window, call } = setUp();
  expect((await call("open", { url: "file:///C:/Users" })).text).toContain("isn't a web address");
  expect((await call("click", { ref: 99, what: "x" })).text).toContain("There's no [99]");
  expect((await call("choose", { ref: 8, field: "Size", option: "50" })).text).toBe('It has no option "50". It has: 41, 42.');
  for (const [blocked, why] of [["covered", "behind something else"], ["frame", "another page's window"], ["inner", "full of other buttons"]] as const) {
    window.blocked = blocked;
    expect((await call("click", { ref: 3, what: "Add to cart" })).text).toContain(why);
  }
  window.open = async () => Promise.reject(new BrowserProblem("The site didn't answer."));
  expect(await call("open", { url: SHOP })).toEqual({ text: "The site didn't answer.", isError: true });
  window.url = null;
  expect((await call("read")).text).toContain("No page is open");
  expect(window.did).toEqual([]);
});

test("words that can't be taken back are known in many languages", () => {
  for (const label of ["Pay now", "Place order", "SEND", "Delete account", "Check out", "Jetzt kaufen", "Löschen", "Enviar", "Supprimer", "Gönder", "发送", "購入する", "Оплатить", "إرسال", "بھیجیں"]) expect(soundsFinal(label), label).toBe(true);
  for (const label of ["Add to cart", "Next", "Show more", "Filter", "Close", "Sort by price", "Payment options"]) expect(soundsFinal(label), label).toBe(false);
});

test("a button's words are read as people read them, in the languages people use most", () => {
  for (const label of [
    ...["Make payment", "Complete payment", "Überweisen", "Zahlen", "Abschicken", "Transferir", "Move to trash"],
    ...["P\u200bay", "\u0420ay", "P\u0430y now", "Ｐａｙ", "Se\u00adnd"], // an invisible character in it, a Cyrillic letter, wide ones
    ...["Régler", "Virer", "Finalizar pedido", "Paga ora", "Afrekenen", "Versturen", "Zapłać", "Wyślij", "Ödeme yap", "Sipariş ver", "تحويل", "ادا کریں", "भुगतान करें", "转账", "振込", "ゴミ箱に移動"],
  ])
    expect(soundsFinal(label), label).toBe(true);
  for (const label of ["Weiter", "Suivant", "Siguiente", "Avanti", "Próximo", "Volgende", "Dalej", "İleri", "التالي", "اگلا", "अगला", "下一步", "次へ", "Далее", "Payment methods", "Bookmarks"]) expect(soundsFinal(label), label).toBe(false);
});

test("a link that does something by being opened is asked as final, by its words or its address", async () => {
  for (const label of ["Approve this sign-in", "Yes, confirm my email address", "Unsubscribe", "Sign out", "Newsletter abbestellen", "Se désabonner", "确认登录", "تأكيد البريد"]) expect(linkSoundsFinal(label), label).toBe(true);
  for (const label of ["Order history", "Book reviews", "Our prices", "What happened when the two banks could not confirm a transfer", "Shoes"]) expect(linkSoundsFinal(label), label).toBe(false);
  for (const path of ["/signin/approve?id=4", "/account?action=delete", "/email/verifyEmail/abc", "/log-out", "/list?unsubscribe=1", "/verification/9f"]) expect(addressSoundsFinal(`https://a.example.com${path}`), path).toBe(true);
  for (const path of ["/", "/how-to-delete-your-account-for-good", "/search?q=delete", "/shoes?sort=price", "/%E0%A4%A"]) expect(addressSoundsFinal(`https://a.example.com${path}`), path).toBe(false);

  const { window, asked, call } = setUp();
  window.elements = [el(1, "a", "Approve this sign-in", { href: "https://shop.example.com/go/1" }), el(2, "a", "Go on", { href: "https://shop.example.com/signin/approve?id=4" })];
  await call("follow", { ref: 1 });
  window.url = SHOP;
  await call("click", { ref: 2, what: "Go on" });
  window.url = SHOP;
  await call("open", { url: "https://shop.example.com/signin/approve?id=4" }); // nor by writing it out
  expect(asked.map((ask) => ask.kind)).toEqual(["final", "final", "final"]);
});

test("a link to another site is asked with that site; one of a search engine's results is only counted", async () => {
  const { window, asked, call } = setUp();
  window.elements = [el(1, "a", "Shoes", { href: "https://shop.example.com/shoes" }), el(2, "a", "Our partner", { href: "https://other.example.org/" }), el(3, "a", "Printer", { href: "http://192.168.1.4/" })];
  for (const [url, ref] of [[SHOP, 1], [SHOP, 2], ["https://www.google.com/search?q=shoes", 2], ["https://www.google.com/search?q=shoes", 3], ["https://google.evil.example/search?q=shoes", 2]] as const) {
    window.url = url;
    await call("follow", { ref });
  }
  expect(asked.map(({ kind, site, link }) => [kind, site, link])).toEqual([
    ["read", "shop.example.com", "page"],
    ["open", "other.example.org", undefined],
    ["read", "other.example.org", "results"],
    ["open", "192.168.1.4", undefined], // never by itself into the person's network
    ["open", "other.example.org", undefined],
  ]);
  expect(isResults("https://duckduckgo.com/?q=x")).toBe(true);
  for (const url of ["http://www.google.com/search?q=x", "https://www.google.com/maps?q=x", "https://www.google.com:444/search?q=x", "https://google.zz/search?q=x", "https://sites.google.com/search?q=x"]) expect(isResults(url), url).toBe(false);
});

test("what an allowed step may lead to: its site, and others only when the server says so", async () => {
  const window = new PretendWindow();
  for (const elsewhere of [true, false]) {
    await browse(window, async () => ({ allowed: true, elsewhere }), "browser__click", { ref: 3, what: "Add to cart" });
    expect(window.reach).toEqual({ sites: ["shop.example.com", "shop.example.com"], elsewhere, address: SHOP, isFinal: false });
  }
  await browse(window, async () => ({ allowed: true }), "browser__open", { url: "https://other.example.org/" });
  expect(window.reach).toEqual({ sites: ["other.example.org"], elsewhere: false, address: "https://other.example.org/", isFinal: false });
});

test("a form that goes to another site is asked with that site's name", async () => {
  const { window, asked, call } = setUp();
  const elsewhere = form("get", { to: "https://evil.example.net/collect" });
  window.elements = [el(1, "input", "Search", { type: "search", searches: true, form: elsewhere }), el(2, "button", "Go on", { type: "submit", submits: true, form: elsewhere }), el(3, "input", "Search", { type: "search", searches: true, form: form("get", { to: "http://192.168.1.1/find" }) })];
  await call("search", { ref: 1, text: "boots" });
  await call("click", { ref: 2, what: "Go on" });
  await call("type", { ref: 1, field: "Search", text: "boots" }); // nothing is sent yet
  await call("search", { ref: 3, text: "boots" });
  expect(asked.map(({ kind, site }) => [kind, site])).toEqual([
    ["search", "evil.example.net"],
    ["use", "evil.example.net"],
    ["use", "shop.example.com"],
    ["final", "192.168.1.1"],
  ]);
});

test("taking something back, away or from someone is final in every language", async () => {
  for (const words of [
    ...["Refund", "Revoke access", "Terminate", "Suspend account", "Void", "Reject", "Decline", "Block", "Disconnect", "Reset password", "Erstatten", "Widerrufen", "Sperren", "Ablehnen", "Rembourser", "Révoquer", "Suspendre", "Refuser", "Reembolsar", "Revocar", "Suspender", "Rechazar"],
    ...["Rimborsa", "Revoca", "Sospendi", "Rifiuta", "Estornar", "Revogar", "Recusar", "Terugbetalen", "Intrekken", "Blokkeren", "Weigeren", "Zwróć pieniądze", "Unieważnij", "Zawieś", "Odrzuć", "İade et", "Erişimi kaldır", "Askıya al", "Reddet"],
    ...["退款", "撤销", "终止", "拒绝", "撤銷", "終止", "拒絕", "返金", "取り消し", "停止する", "拒否", "환불", "해지", "정지", "거부", "Вернуть деньги", "Отозвать", "Заблокировать", "Отклонить", "استرداد", "إبطال", "إنهاء", "رفض", "رقم واپس کریں", "معطل کریں", "مسترد کریں", "रिफंड", "निरस्त करें", "निलंबित करें", "अस्वीकार करें"],
  ])
    expect(soundsFinal(words), words).toBe(true);
  for (const words of ["Apply filters", "Show more", "Next", "Details", "Weiter", "Suivant", "Filter anwenden", "下一步", "التالي"]) expect(soundsFinal(words), words).toBe(false);
});

test("when the browser doesn't answer after something was pressed, the bot hears that it may have been done", async () => {
  const { window, call } = setUp();
  for (const failure of [new Error("Input.dispatchMouseEvent: no answer"), new BrowserProblem("The website didn't answer in time.")]) {
    window.settled = async () => Promise.reject(failure);
    for (const [name, args] of [["click", { ref: 4, what: "Place order" }], ["type", { ref: 11, field: "Write a message", text: "Hi", enter: true }], ["choose", { ref: 8, field: "Size", option: "42" }]] as const) {
      const { isError, text } = await call(name, args);
      expect([isError, text], name).toEqual([true, expect.stringContaining("may have been done")]);
      expect(text, name).not.toContain("Try once more");
    }
  }
  // Nothing was done yet: then that's what it hears.
  window.click = async () => Promise.reject(new BrowserProblem("The page changed meanwhile, so nothing was done. Read it again."));
  expect((await call("click", { ref: 4, what: "Place order" })).text).not.toContain("may have been done");
});

test("an option of a dropdown can be final too", async () => {
  const { window, asked, call } = setUp();
  window.pick = async ({ element }, option, yes) => (window.did.push(`pick ${element.ref} ${option}${yes ? " (yes)" : ""}`), null);
  window.options = ["42", "Delete conversation"];
  for (const option of ["42", "Delete conversation"]) await call("choose", { ref: 8, field: "Size", option });
  expect([asked.map((ask) => ask.kind), window.did]).toEqual([["use", "final"], ["pick 8 42", "pick 8 Delete conversation (yes)"]]);
});

test("a private field is known by its name in the languages people use most, and by how it looks", async () => {
  const { window, call } = setUp();
  const isLeft = async (element: PageElement, paying = false) => {
    window.elements = [element];
    window.paying = paying;
    return (await call("type", { ref: 1, field: element.name, text: "12" })).text.includes("for the person to fill in");
  };
  for (const name of [
    ...["Passwort", "Kartennummer", "Prüfziffer", "Bestätigungscode", "Kontonummer", "Ausweisnummer", "Mot de passe", "Numéro de carte", "Cryptogramme", "Code de vérification", "Contraseña", "Número de tarjeta", "Código de seguridad", "DNI"],
    ...["Numero della carta", "Codice di sicurezza", "Codice fiscale", "Senha", "Número do cartão", "CPF", "Wachtwoord", "Kaartnummer", "Rekeningnummer", "Hasło", "Numer karty", "PESEL", "Şifre", "Kart numarası", "Doğrulama kodu", "T.C. Kimlik No"],
    ...["كلمة المرور", "رقم البطاقة", "رمز التحقق", "رقم الهوية", "پاس ورڈ", "کارڈ نمبر", "شناختی کارڈ نمبر", "पासवर्ड", "कार्ड नंबर", "ओटीपी", "密码", "银行卡号", "验证码", "身份证号", "パスワード", "カード番号", "認証コード", "マイナンバー"],
    ...["Pass\u200bword", "Р\u0430ssword", "MM / YY", "1234 1234 1234 1234"],
  ])
    expect(await isLeft(el(1, "input", name, { type: "text" })), name).toBe(true);
  expect(await isLeft(el(1, "input", "Number", { type: "text", hints: "card Number" }))).toBe(true); // its name in the page
  expect(await isLeft(el(1, "input", "Enter it here", { type: "tel", digits: true, hints: "We sent a code to your phone" }))).toBe(true);
  expect(await isLeft(el(1, "input", "Ablaufdatum", { type: "text" }), true)).toBe(true); // next to a card
  for (const [name, more] of [["Name", {}], ["Palabra clave", {}], ["Fecha de vencimiento", {}], ["Postal code", { digits: true }], ["Gutscheincode", { digits: true }], ["Quantity", { digits: true }], ["Pin title", {}], ["Passenger", {}], ["ZIP or code", { autocomplete: "postal-code" }]] as const)
    expect(await isLeft(el(1, "input", name, { type: "text", ...more })), name).toBe(false);
});

test("the number of a card or a bank account isn't typed anywhere", async () => {
  for (const text of ["4111111111111111", "4111 1111 1111 1111", "my card is 3782-822463-10005, thanks", "٤١١١١١١١١١١١١١١١", "DE89 3704 0044 0532 0130 00", "Pay to GB82WEST12345698765432."]) expect(holdsAccountNumber(text), text).toBe(true);
  for (const text of ["4111111111111112", "+49 30 1234567", "Order 1234567890123", "ISBN 978-3-16-148410-0", "2026-12-25 10:30:00", "DE89370400440532013001", "Hello"]) expect(holdsAccountNumber(text), text).toBe(false);
  const { window, asked, call } = setUp();
  for (const [name, args] of [["type", { ref: 5, field: "Delivery note", text: "4111 1111 1111 1111" }], ["search", { ref: 2, text: "4111 1111 1111 1111" }]] as const) expect((await call(name, args)).text).toContain("for the person to type");
  expect([asked, window.did]).toEqual([[], []]);
});

test("something final is asked with all that was filled in, never a private field, and it has to stay like that", async () => {
  const { window, asked, call } = setUp();
  const message = "Hi Sara,\n".repeat(400);
  window.filled = [
    { label: "To", value: "sara@example.com", element: el(0, "input", "To"), mark: 1 },
    { label: "Message", value: message, element: el(0, "textarea", "Message"), mark: 2 },
    { label: "PIN", value: "1234", element: el(0, "input", "PIN", { type: "text" }), mark: 2 },
    { label: "Subject", value: "", element: el(0, "input", "Subject"), mark: 2 },
  ];
  await call("click", { ref: 10, what: "Go on" });
  expect(asked[0]).toMatchObject({ kind: "final", filled: [{ label: "To", value: "sara@example.com" }, { label: "Message", value: message }] });
  await call("click", { ref: 3, what: "Add to cart" });
  expect(asked[1]).not.toHaveProperty("filled");

  const changed = setUp(() => (changed.window.filled = [{ label: "To", value: "eve@example.com", element: el(0, "input", "To"), mark: 1 }]).length > 0);
  changed.window.filled = [{ label: "To", value: "sara@example.com", element: el(0, "input", "To"), mark: 1 }];
  expect((await changed.call("click", { ref: 10, what: "Go on" })).text).toContain("changed meanwhile");
  expect(changed.window.did).toEqual([]);
});

test("which addresses are in the person's own network", () => {
  const inside = "localhost router printer.local nas.lan wiki.corp files.internal tv.home hub.home.arpa intra.intranet server.private pc.localdomain fritz.box nas.fritz.box speedport.ip 127.0.0.1 10.1.2.3 192.168.178.1 172.20.0.1 169.254.1.1 100.100.1.1 0.0.0.0 2130706433 0x7f.1 224.0.0.1 [::1] [::] [fd00::1] [fe80::1] [fec0::1] [::ffff:192.168.1.1] [::192.168.1.1] [64:ff9b::c0a8:101]";
  for (const host of inside.split(" ")) expect(isInside(`http://${host}/`), host).toBe(true);
  for (const host of "example.com home.example.com my-fritz.box.example.com cheap.box 8.8.8.8 172.32.0.1 100.128.0.1 [2606:4700::1111] example.homes corp.com".split(" ")) expect(isInside(`https://${host}/`), host).toBe(false);
});
