// @vitest-environment node
// The site checks on the same cases as the engine and the service (tests/test_shared_cases.py): the file gives the number of reasons.
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { heightsOf, siteProblems, type HeightSetting, type Site } from "./site_geometry";

interface SiteCase extends Site {
  reasons: number;
  heights?: { max?: HeightSetting; base?: HeightSetting };
}

const { cases } = JSON.parse(readFileSync("../tests/data/site_check_cases.json", "utf8")) as { cases: SiteCase[] };

test.each(cases.map((each) => [each.name, each] as const))("%s: as many reasons as the service gives", (_name, { reasons, heights, ...site }) => {
  const problems = siteProblems(site, heights === undefined ? undefined : heightsOf(heights));
  expect(problems.length, problems.join("; ")).toBe(reasons);
});
