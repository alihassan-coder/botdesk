/** Skill names (ADR 0025): lowercase letters, digits and hyphens, like `launch-posts`, at most 64. */

const NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

/** What you type, as a skill name: lowercase, spaces and underscores as hyphens, nothing else kept. */
export function toSkillName(typed: string): string {
  return typed
    .toLowerCase()
    .replace(/[\s_]+/g, "-")
    .replace(/[^a-z0-9-]/g, "")
    .replace(/-{2,}/g, "-")
    .slice(0, 64);
}

/** Why a name won't do, or null when it will. A trailing hyphen is still being typed, so it's only refused at the start. */
export function skillNameProblem(name: string): string | null {
  if (name.startsWith("-")) return "Start with a letter or a digit.";
  const finished = name.replace(/-$/, "");
  if (!finished || !NAME.test(finished)) return "Use lowercase letters, digits and hyphens, like customer-replies.";
  if (name.endsWith("-")) return "End with a letter or a digit.";
  return null;
}
