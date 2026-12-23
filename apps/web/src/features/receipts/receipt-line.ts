import type { ReceiptPart, ReceiptState } from "@/data/types";

const COUNTED: [ReceiptState, string][] = [
  ["confirmed", "confirmed"],
  ["fixed", "fixed"],
  ["not_done", "not done"],
  ["not_confirmed", "not confirmed"],
  ["unchecked", "can't be checked"],
];

/** "Checked by GPT · 2 confirmed · 1 not confirmed": the receipt in one line, without the zeros. */
export function receiptLine({ checker, note, rows }: ReceiptPart): string {
  const counts = COUNTED.flatMap(([state, words]) => {
    const count = rows.reduce((sum, row) => sum + (row.state === state ? row.count - (row.undone?.count ?? 0) : 0), 0);
    return count > 0 ? [`${count} ${words}`] : [];
  });
  const undone = rows.reduce((sum, row) => sum + (row.undone?.count ?? 0), 0);
  if (undone > 0) counts.push(`${undone} undone`);
  const who = checker
    ? [checker.sameCompany ? `Checked by another ${checker.name} model` : `Checked by ${checker.name}`]
    : note ? ["Not checked by another AI"] : [];
  return [...who, ...counts].join(" · ");
}
