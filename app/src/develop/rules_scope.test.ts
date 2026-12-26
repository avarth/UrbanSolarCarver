// @vitest-environment node
// Whom Develop's rules apply to, read from the settings the massing reads (rules_scope.ts).
import { expect, test } from "vitest";
import { entriesOfSharedRules, rulesScope, type SiteRuleValues } from "./rules_scope";

const SHARED: SiteRuleValues = { floor_area_ratio: 2, site_coverage: 0.5, height_limit: null };

test("one set for the sites as a whole, the same set on each site, or rules of each site's own", () => {
  expect(rulesScope(false, null, SHARED)).toBe("whole");
  expect(rulesScope(false, { A: { floor_area_ratio: 3 } }, SHARED)).toBe("whole");       // a table kept from before does not count
  expect(rulesScope(true, null, SHARED)).toBe("each");
  expect(rulesScope(true, { A: { ...SHARED } }, SHARED)).toBe("own");                    // just switched: still the shared values
  expect(rulesScope(true, { A: { floor_area_ratio: 3 } }, SHARED)).toBe("own");
});

test("a site that only does not receive a transfer has no rules of its own, unless they differ from the shared ones", () => {
  expect(rulesScope(true, { A: { ...SHARED, receives: false } }, SHARED)).toBe("each");
  expect(rulesScope(true, { A: { receives: false } }, SHARED)).toBe("own");              // the massing reads it as no limits
});

test("with shared rules only the sites that do not receive keep an entry, and it repeats the shared rules", () => {
  expect(entriesOfSharedRules(null, SHARED)).toBeNull();
  expect(entriesOfSharedRules({ A: { floor_area_ratio: 9 }, B: { receives: true } }, SHARED)).toBeNull();
  expect(entriesOfSharedRules({ A: { floor_area_ratio: 9, receives: false }, B: {} }, SHARED)).toEqual({ A: { ...SHARED, receives: false } });
});
