// @vitest-environment node
// Develop's rules per site are stored by site name (site_rules): they follow a renamed site and leave with a deleted one.
import { expect, test } from "vitest";
import { siteRulesAfterSitesChange } from "./site_rules_following";

const site = (name: string) => ({ name, points: [[0, 0, 0], [10, 0, 0], [10, 10, 0]] as [number, number, number][], height: 20 });
const RULES = { "Site 1": { floor_area_ratio: 2 }, "Site 2": { floor_area_ratio: 6, receives: false } };

test("a renamed site takes its rules to its new name", () => {
  expect(siteRulesAfterSitesChange(RULES, [site("Site 1"), site("Site 2")], [site("Site 1"), site("North plot")]))
    .toEqual({ "Site 1": { floor_area_ratio: 2 }, "North plot": { floor_area_ratio: 6, receives: false } });
});

test("a deleted site's rules are dropped, so a new site of the same name starts from the shared values", () => {
  expect(siteRulesAfterSitesChange(RULES, [site("Site 1"), site("Site 2")], [site("Site 1")])).toEqual({ "Site 1": { floor_area_ratio: 2 } });
});

test("a change that touches no name returns the same rules, and no rules stay none", () => {
  const moved = { ...site("Site 2"), height: 30 };
  expect(siteRulesAfterSitesChange(RULES, [site("Site 1"), site("Site 2")], [site("Site 1"), moved])).toBe(RULES);
  expect(siteRulesAfterSitesChange(RULES, [site("Site 1"), site("Site 2")], [site("Site 1"), site("Site 2"), site("Site 3")])).toBe(RULES);
  expect(siteRulesAfterSitesChange(null, [site("Site 1")], [site("Other")])).toBeNull();
});

test("a rename to a name another site has leaves that site's rules as they are", () => {
  expect(siteRulesAfterSitesChange(RULES, [site("Site 1"), site("Site 2")], [site("Site 1"), site("Site 1")])).toEqual({ "Site 1": { floor_area_ratio: 2 } });
});
