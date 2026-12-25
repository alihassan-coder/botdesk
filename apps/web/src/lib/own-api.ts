import type { OwnApi, OwnApiInput, OwnApiKeyKind } from "@/data/types";
import { pluralize } from "./format";

/** Words and small rules for "Connect any API" (ADR 0060). Pure, so they're easy to test. */

export const KEY_KINDS: { value: OwnApiKeyKind; label: string; hint: string }[] = [
  { value: "bearer", label: "Bearer token", hint: "The most common. Sent as “Authorization: Bearer …”." },
  { value: "header", label: "A header of its own", hint: "Like “X-API-Key”. The documentation says what it's called." },
  { value: "basic", label: "User name and password", hint: "Some apps want the key as the user name, with no password." },
  { value: "query", label: "Part of the address", hint: "Like “?api_key=…”. BotDesk adds it, and never shows it." },
  { value: "none", label: "No key", hint: "Anyone can read this app." },
];

export interface OwnApiForm {
  name: string;
  address: string;
  about: string;
  keyKind: OwnApiKeyKind;
  keyName: string;
  key: string;
  docsUrl: string;
}

export const formOf = (api: OwnApi | null): OwnApiForm => ({
  name: api?.name ?? "",
  address: api?.address ?? "",
  about: api?.about ?? "",
  keyKind: api?.keyKind ?? "bearer",
  keyName: api?.keyName ?? "",
  key: "",
  docsUrl: api?.docsUrl ?? "",
});

/** What is sent: only what this kind of key needs, and no key when the saved one should stay. */
export function inputOf(form: OwnApiForm): OwnApiInput {
  const [keyName, key, docsUrl] = [form.keyName.trim(), form.key.trim(), form.docsUrl.trim()];
  const named = form.keyKind === "header" || form.keyKind === "query" || form.keyKind === "basic";
  return {
    name: form.name.trim(),
    address: form.address.trim(),
    about: form.about.trim(),
    keyKind: form.keyKind,
    ...(named && keyName ? { keyName } : {}),
    ...(form.keyKind !== "none" && key ? { key } : {}),
    ...(docsUrl ? { docsUrl } : {}),
  };
}

const placeOf = (address: string): string => {
  try {
    return new URL(address.trim()).origin;
  } catch {
    return "";
  }
};

/** The saved key stays only while the app is in the same place: a key must not travel to another one by an edit. */
export const keepsKey = (form: OwnApiForm, saved: OwnApi | null): boolean =>
  saved !== null && saved.keyKind !== "none" && form.keyKind !== "none" && placeOf(form.address) === placeOf(saved.address);

/** Its first key makes it the organization's account: its bots lose it, since a member may have switched it on for them. */
export const losesBots = (form: OwnApiForm, saved: OwnApi | null): boolean => saved?.keyKind === "none" && form.keyKind !== "none";

/** What an answer to "Try it" was about: with any of these changed it says nothing any more. */
export const askedOf = (form: OwnApiForm, path: string): string =>
  JSON.stringify([form.address.trim(), form.keyKind, form.keyName.trim(), form.key.trim(), path.trim()]);

/** Whether something needed is still empty. */
export function isMissing(form: OwnApiForm, saved: OwnApi | null): boolean {
  if (!form.name.trim() || !form.address.trim()) return true;
  if (form.keyKind === "none") return false;
  if ((form.keyKind === "header" || form.keyKind === "query") && !form.keyName.trim()) return true;
  if (form.keyKind === "basic" && form.keyName.trim()) return false; // a key can be the user name, with no password
  return !form.key.trim() && !keepsKey(form, saved);
}

/** What bots know about how it works, for its row and after connecting it. */
export function docsLine({ docsKind, operationCount, operationsLeftOut }: Pick<OwnApi, "docsKind" | "operationCount" | "operationsLeftOut">): string {
  if (docsKind === "page") return "Bots read its documentation page";
  if (docsKind === "none") return "No documentation found";
  return `Bots can look up ${pluralize(operationCount, "thing")} it can do${operationsLeftOut > 0 ? `, ${operationsLeftOut} more left out` : ""}`;
}
