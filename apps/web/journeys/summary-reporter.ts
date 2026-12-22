import { appendFileSync, readFileSync } from "node:fs";
import type { FullResult, Reporter, TestCase, TestResult, TestStep } from "@playwright/test/reporter";

type Broken = { story: string; device: string; doing: string; why: string };

/**
 * Says in plain words which journey broke and at which step: in the log, and on the page GitHub
 * shows for the run. The log also gets what was on the screen, so most failures need no download.
 */
export default class SummaryReporter implements Reporter {
  private walked = 0;
  private broken: Broken[] = [];

  onTestEnd(test: TestCase, result: TestResult) {
    if (result.status === "skipped") return;
    this.walked += 1;
    if (result.status === test.expectedStatus) return;
    const device = test.parent.project()?.name ?? "";
    this.broken.push({ story: test.title, device, doing: stepThatBroke(result.steps) ?? "Starting", why: firstLines(result.error) });
    const screen = result.attachments.find((attachment) => attachment.name === "error-context")?.path;
    if (screen) console.log(`\nWhat was on the screen when "${test.title}" (${device}) broke:\n${readFileSync(screen, "utf8")}`);
  }

  onEnd(result: FullResult) {
    const summary = this.summary(result);
    console.log(`\n${summary}`);
    if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, `${summary}\n`);
  }

  private summary(result: FullResult): string {
    if (this.walked === 0) return "## The app didn't start, so no journey was walked\n\nThe API's, worker's and web app's logs say why.";
    if (this.broken.length === 0 && result.status === "passed") return `## All ${this.walked} journeys work`;
    const lines = this.broken.map(
      ({ story, device, doing, why }) => `- **${story}** (${device})\n  - It broke at: ${doing}\n  - ${why}`,
    );
    return [`## ${this.broken.length} of ${this.walked} journeys broke`, "", ...lines].join("\n");
  }
}

/** The innermost of our own steps that failed. */
function stepThatBroke(steps: TestStep[]): string | undefined {
  const failed = steps.find((step) => step.error);
  if (!failed) return undefined;
  return stepThatBroke(failed.steps) ?? (failed.category === "test.step" ? failed.title : undefined);
}

/** What Playwright expected and found, without its colours and call log. */
function firstLines(error: TestResult["error"]): string {
  const colours = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*m`, "g");
  const text = (error?.message ?? "It took too long.").replace(colours, "");
  return text.split(/Call log:/)[0].split("\n").map((line) => line.trim()).filter(Boolean).slice(0, 5).join(" · ");
}
