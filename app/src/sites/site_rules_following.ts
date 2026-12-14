// Develop's rules per site are stored by the site's name (the shared setting site_rules, read by the massing). A site's name is the
// user's to change and a deleted site's name is given to the next one drawn ("Site 2"), so the stored rules follow each change of the
// sites: a renamed site takes its entry to its new name, and an entry no site has any more is dropped.
import type { Site } from "./site_geometry";

type SiteRulesByName = Record<string, unknown>;

/**
 * The stored rules after the sites went from *previous* to *next*; the same object when nothing changes, so the caller can tell.
 *
 * A rename is a site at the same place in a list of the same length whose name changed. Its entry moves to the new name unless
 * another site has that name already (its rules stay as they are).
 */
export function siteRulesAfterSitesChange<Rules extends SiteRulesByName | null>(rules: Rules, previous: readonly Site[], next: readonly Site[]): Rules {
  if (rules === null) return rules;
  const followed: SiteRulesByName = { ...rules };
  if (previous.length === next.length) {
    next.forEach((site, index) => {
      const before = previous[index].name;
      if (site.name === before || !(before in followed)) return;
      if (!(site.name in followed)) followed[site.name] = followed[before];
    });
  }
  const names = new Set(next.map((site) => site.name));
  for (const name of Object.keys(followed)) {
    if (!names.has(name)) delete followed[name];
  }
  const unchanged = Object.keys(followed).length === Object.keys(rules).length && Object.keys(followed).every((name) => followed[name] === rules[name]);
  return unchanged ? rules : followed as Rules;
}
