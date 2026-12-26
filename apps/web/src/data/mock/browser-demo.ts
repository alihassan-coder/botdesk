import type { Approval, Bot, HeldRequest, Message, Thread } from "../types";

/**
 * MOCK DATA: a bot that uses websites in a browser on Ali's PC (ADR 0058, 0064). Office Manager orders what the office
 * needs from a shop that doesn't exist, and what the shop's pages want to send waits for Ali. Three cards: an order
 * with a part nobody can read, two requests at once with a long form, and one without a picture. The pictures of the
 * window are drawn (public/demo). Only src/data/store.ts imports this, by way of fixtures.ts.
 */

const botId = "b_office";
const threadId = "t_office";
const SHOP = "https://kettlewick.example";

export const bot = (createdAt: string): Bot => ({
  id: botId, name: "Office Manager", handle: "office", role: "Supplies and bookings",
  description: "Keeps the kitchen and the desks stocked, and books what the team needs.",
  avatarColor: "orange", status: "waiting-approval", statusText: "3 steps waiting for you",
  modelId: "desktop:claude-code/sonnet", securityLevel: "ask-before-acting", computerMode: "own", computer: "browser", browserOnComputer: true, connectionIds: [],
  instructions: "Order from Kettlewick. Stay under $60 a week.", createdAt, monthlyBudgetUsd: 10, spentThisMonthUsd: 0, memoryEnabled: true,
});

export const thread = (lastMessageAt: string): Thread => ({
  id: threadId, kind: "dm", title: "Office Manager", botId, participants: [{ type: "user", id: "u_me" }, { type: "bot", id: botId }],
  lastMessageAt, lastMessagePreview: "The basket is ready. It comes to $51.25.", unread: 0,
});

const step = {
  botId, threadId, status: "pending" as const, riskClass: "destructive" as const, tool: "local.claude-code.browser.send",
  reason: "level=Ask before acting · risk=destructive · tainted=yes → ask", tainted: true,
  desktop: { id: "dk_ali_pc", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" },
};
/** A press on a page of the shop: its title, and what BotDesk says of it besides. */
const press = (title: string, page: string) => ({
  ...step, title, summary: SHOP + page,
  preview: [{ label: "Site", value: "kettlewick.example" }, { label: "Action", value: title }, { label: "Address", value: SHOP + page }],
});
const fields = (all: Record<string, string>): HeldRequest["fields"] => Object.entries(all).map(([label, value]) => ({ label, value }));

export const approvals = (requestedAt: string): Approval[] => [
  {
    ...press("Click the \"Place order\" button", "/checkout"), id: "a_order", requestedAt, hasPicture: true,
    sends: [{
      method: "POST", address: `${SHOP}/checkout/place`,
      fields: [
        ...fields({
          "items 1 · name": "House blend, whole beans, 1 kg", "items 1 · quantity": "2", "items 2 · name": "Oat milk, box of six", "items 2 · quantity": "1",
          "deliver to": "Acme Labs, 2nd floor, 14 Mill Lane, Leeds LS1 4DT", "arrives": "2026-11-17", "repeat": "no", "total": "51.25", "currency": "USD", "paid with": "Card ending 4417",
        }),
        { label: "security code", value: "", covered: "private" },
      ],
      unread: "The page sends 2 KB we can't read.",
    }],
    pageWords: [{ label: "It says", value: "Place order" }, { label: "Around it", value: "Items $47.00, Delivery $4.25, Total $51.25, Your card is charged when you place the order." }],
  },
  {
    ...press("Click the \"Save and continue\" button", "/business/account"), id: "a_account", requestedAt, hasPicture: true,
    sends: [
      {
        method: "PUT", address: `${SHOP}/api/business/account`,
        fields: [
          ...fields({ "company · name": "Acme Labs", "company · VAT number": "GB 000 0000 00", "company · kind": "Software", "company · people": "12" }),
          { label: "contact · first name", value: "", covered: "typed" },
          { label: "contact · last name", value: "", covered: "typed" },
          { label: "contact · phone", value: "", covered: "typed" },
          ...fields({
            "contact · email": "office@acme.dev", "contact · role": "Office", "address · line 1": "14 Mill Lane", "address · line 2": "2nd floor", "address · city": "Leeds",
            "address · postcode": "LS1 4DT", "address · country": "GB", "bill to · same address": "true", "bill to · email": "office@acme.dev", "terms · days": "30",
            "terms · limit": "500.00", "terms · accepted": "true", "delivery · floor": "2", "delivery · note": "Ring twice. The lift is on the left, past the bike rack.", "language": "en-GB",
          }),
        ],
      },
      { method: "POST", address: "https://news.kettlewick.example/subscribe", fields: fields({ email: "office@acme.dev", lists: "offers, news, partners" }) },
    ],
    pageWords: [{ label: "It says", value: "Save and continue" }, { label: "Around it", value: "Keep me posted about offers and news" }],
  },
  {
    ...press("Click the \"Check stock\" button", "/coffee/house-blend"), id: "a_stock", requestedAt,
    sends: [{ method: "POST", address: `${SHOP}/api/shop`, fields: fields({ op: "stock", product: "house-blend-1kg" }) }],
    pageWords: [{ label: "It says", value: "Check stock" }],
    alwaysAllow: { stillAsksWhenTainted: false, sends: "POST kettlewick.example/api/shop (op: stock)" },
  },
];

/** Where the pictures of the window are, by approval. */
export const pictures: Record<string, string> = { a_order: "/demo/shop-checkout.svg", a_account: "/demo/shop-account.svg" };

export const messages = (askedAt: string, repliedAt: string): Message[] => [
  { id: "m70", threadId, author: { type: "user", id: "u_me" }, createdAt: askedAt, parts: [{ type: "text", text: "We're out of coffee and oat milk. Order the usual, and set us up with a business account there." }] },
  { id: "m71", threadId, author: { type: "bot", id: botId }, createdAt: repliedAt, parts: [
    { type: "text", text: "The basket is ready. It comes to $51.25." },
    ...["a_order", "a_account", "a_stock"].map((approvalId) => ({ type: "approval" as const, approvalId })),
  ] },
];
