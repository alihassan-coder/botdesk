import type { ApiAwayReport } from "@/data/api/types";

export const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

export type AwayChange = Partial<Omit<ApiAwayReport, "counts">>;

/** The API's away report (`GET /orgs/{id}/away`) after 8 quiet hours, plus what a test puts in, counted. */
export function emptyAwayReport(change: AwayChange = {}): ApiAwayReport {
  const { done = [], failed = [], approvals = [], checks = [] } = change;
  return {
    since: minutesAgo(8 * 60), until: minutesAgo(0), firstVisit: false, more: false, nextUp: [], dailyEmail: { available: false, minute: null, confirmed: false },
    ...change, done, failed, approvals, checks,
    counts: {
      done: done.filter((i) => i.outcome === "done").length,
      answered: done.filter((i) => i.outcome === "answered").length,
      failed: failed.length,
      needsYou: approvals.length + checks.length,
    },
  };
}
