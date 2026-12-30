// @vitest-environment node
// The project-name rule on the same cases as the service (tests/test_shared_cases.py).
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { projectNameProblem, storedProjectName } from "./ProjectDialogs";

interface NameCase {
  name: string;
  typed: string;
  stored: string | null;
}

const { cases } = JSON.parse(readFileSync("../tests/data/project_name_cases.json", "utf8")) as { cases: NameCase[] };

test.each(cases.map((each) => [each.name, each] as const))("%s: stored or refused as by the service", (_name, { typed, stored }) => {
  if (stored === null) expect(projectNameProblem(typed)).not.toBeNull();
  else {
    expect(projectNameProblem(typed)).toBeNull();
    expect(storedProjectName(typed)).toBe(stored);
  }
});
