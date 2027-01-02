// @vitest-environment node
// The analysis period and the time bases in words, on the same cases as the run report (tests/test_shared_cases.py).
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { messages } from "./messages";

interface PeriodCase {
  name: string;
  /** Month, day and hour. */
  start: [number, number, number];
  end: [number, number, number];
  text: string;
}

const { cases, time_bases: timeBases } = JSON.parse(readFileSync("../tests/data/analysis_period_cases.json", "utf8")) as {
  cases: PeriodCase[];
  time_bases: Record<string, string>;
};

test.each(cases.map((each) => [each.name, each] as const))("%s: written as in the run report", (_name, { start, end, text }) => {
  // The app keeps the hour and its unit on one line with a no-break space.
  expect(messages.periodSummary(...start, ...end).replace("\u00a0", " ")).toBe(text);
});

test("the time bases have the names of the run report", () => {
  expect(messages.timeBasisChoices).toEqual(timeBases);
});
