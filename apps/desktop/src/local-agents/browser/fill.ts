/*
 * A form filled in as one step (ADR 0058): a person sees every field with what goes into it on one card, instead of a
 * card for each. It only fills in: what the page wants to send meanwhile is refused.
 */
import { BrowserProblem, find, hasOption, IN_THE_WAY, inRow, NothingDone, PRIVATE, refind, type BrowseAsk, type BrowserDriver } from "./driver";
import { isCalled, isDropdown, isField, isPrivate, isSearchBox, kindOf, siteOf, type Found, type Place } from "./page";
import { holdsAccountNumber, soundsLikeExpiry } from "./words";

interface Step {
  seen: Found;
  value: string;
  /** As the card calls it. */
  label: string;
  how: "type" | "pick" | "tick";
}

const YES = /^(?:yes|true|on|ticked|checked)$/i;
const NO = /^(?:no|false|off|unticked|unchecked)$/i;
const SETS_ITSELF = new Set(["date", "time", "datetime-local", "month", "week"]);

/** Answers with what was filled in. Asks once, with every field and its value. */
export async function fillIn(driver: BrowserDriver, place: Place, wanted: unknown, allowed: (ask: BrowseAsk) => Promise<void>): Promise<string> {
  const steps: Step[] = [];
  for (const each of Array.isArray(wanted) ? wanted : []) steps.push(await lookAt(driver, (each ?? {}) as Record<string, unknown>));
  if (steps.length === 0) throw new BrowserProblem("Say in fields what goes where: each with its ref, its field's words and the value.");
  if (steps.length > 30) throw new BrowserProblem("That's more than 30 fields: fill them in in smaller parts.");
  const site = siteOf(place.address);
  await allowed({
    kind: "type",
    site,
    title: `Fill in ${steps.length === 1 ? "a field" : `${steps.length} fields`} on ${site}`,
    address: place.address,
    filled: steps.map(({ label, value }) => ({ label, value })),
  });
  // All of them are still what the person saw, before the first is filled in.
  for (const { seen } of steps) if (!(await refind(driver, seen))) throw new BrowserProblem("The page changed meanwhile, so nothing was filled in. Read it again.");
  const done: string[] = [];
  for (const [at, step] of steps.entries()) {
    try {
      await fill(driver, step);
      done.push(step.label);
    } catch (error) {
      const why = error instanceof BrowserProblem ? error.message : "The browser on this computer didn't answer.";
      const rest = steps.slice(at + 1).map(({ label }) => label);
      throw new BrowserProblem(`${done.length > 0 ? `Filled in: ${done.join(", ")}. ` : ""}Not "${step.label}": ${why}${rest.length > 0 ? ` These were left out after it: ${rest.join(", ")}.` : ""}`);
    }
  }
  return `Filled in: ${done.join(", ")}.`;
}

/** Whether this can be filled in at all, before anyone is asked. */
async function lookAt(driver: BrowserDriver, { ref: number, field, value: words }: Record<string, unknown>): Promise<Step> {
  const ref = Number(number);
  if (!Number.isInteger(ref) || ref < 1) throw new BrowserProblem("ref is the number of an element in the page's list, for each field.");
  const seen = await find(driver, ref);
  const { element: el } = seen;
  const value = typeof words === "string" ? words : typeof words === "number" || typeof words === "boolean" ? String(words) : "";
  if (isPrivate(el) || (seen.paying && isField(el) && soundsLikeExpiry(`${el.name} · ${el.hints}`))) throw new BrowserProblem(`[${ref}]: ${PRIVATE}`);
  const how = isDropdown(el) ? "pick" : seen.ticked !== null ? "tick" : "type";
  if (how === "type" && !isField(el)) throw new BrowserProblem(`[${ref}] is a ${kindOf(el)}, not a field.`);
  if (typeof field !== "string" || !isCalled(el, field)) throw new BrowserProblem(el.name ? `[${ref}] reads "${el.name}". Use its own words as the field.` : `[${ref}] has no words on it, so a person couldn't tell what they approve. Ask them to do it with browser__ask_person.`);
  if (holdsAccountNumber(value)) throw new BrowserProblem(`There's a card or bank account number for "${el.name}", and that's for the person to type. Ask them with browser__ask_person.`);
  if (how === "pick") hasOption(seen, value);
  if (how === "tick" && !YES.test(value) && !(NO.test(value) && el.type !== "radio" && el.role !== "radio")) throw new BrowserProblem(`[${ref}] is a ${kindOf(el)}: its value is yes${el.type === "radio" ? "" : " or no"}.`);
  return { seen, how, value: how === "tick" ? (YES.test(value) ? "Yes" : "No") : value, label: `${el.name}${inRow(seen)}` };
}

async function fill(driver: BrowserDriver, { seen, value, how }: Step): Promise<void> {
  // Filling in one can draw the others anew.
  const at = await refind(driver, seen);
  if (!at) throw new NothingDone("the page changed after the field before it. Read it again.");
  if (how === "type") await driver.type(at, value, null);
  if (how === "pick") await driver.pick(at, value, null);
  if (how === "tick" && at.ticked !== (value === "Yes")) {
    if (at.blocked) throw new BrowserProblem(IN_THE_WAY[at.blocked](at.element.ref));
    await driver.click(at, null);
  }
  // What a page does then, it does at once. In a search box or a text box that's only suggesting something.
  if (how !== "type" || SETS_ITSELF.has(at.element.type) || isSearchBox(at.element)) await driver.rests();
}
