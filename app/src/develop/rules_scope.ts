// Whom Develop's rules (FAR, coverage, height limit) apply to with drawn sites, read from the settings the massing reads:
// - "whole": one set of rules, the sites taken together as one plot (rules_per_site off);
// - "each": the same set, each site trimmed on its own and against its own area (rules_per_site on, no site has rules of its own);
// - "own": each site has rules of its own, stored by its name (site_rules).
// The massing gives the shared rules to a site without an entry, and no limits to an entry without rules. So while the rules are
// shared a site has an entry only when it does not receive a transfer, and that entry repeats the shared rules.

export interface SiteRuleValues {
  floor_area_ratio: number | null;
  site_coverage: number | null;
  height_limit: number | null;
}

/** A site's stored entry: its rules and whether it receives a transfer (absent: it does). */
export type StoredSiteRules = Partial<SiteRuleValues> & { receives?: boolean };

export type SiteRulesByName = Record<string, StoredSiteRules>;

export type RulesScope = "whole" | "each" | "own";

export const RULE_FIELDS: (keyof SiteRuleValues)[] = ["floor_area_ratio", "site_coverage", "height_limit"];

/** The rules of the site *name*: its own, or the shared ones when it has no entry. */
export function rulesOfSite(name: string, siteRules: SiteRulesByName | null, shared: SiteRuleValues): SiteRuleValues {
  const own = siteRules?.[name];
  return own === undefined ? shared : { floor_area_ratio: own.floor_area_ratio ?? null, site_coverage: own.site_coverage ?? null,
                                         height_limit: own.height_limit ?? null };
}

export function rulesScope(perSite: boolean, siteRules: SiteRulesByName | null, shared: SiteRuleValues): RulesScope {
  if (!perSite) return "whole";
  const own = Object.entries(siteRules ?? {}).some(([name, entry]) => {
    const rules = rulesOfSite(name, siteRules, shared);
    return entry.receives !== false || RULE_FIELDS.some((field) => rules[field] !== shared[field]);
  });
  return own ? "own" : "each";
}

/** The entries while every site takes the *shared* rules: only the sites that do not receive a transfer keep one. */
export function entriesOfSharedRules(siteRules: SiteRulesByName | null, shared: SiteRuleValues): SiteRulesByName | null {
  const kept = Object.entries(siteRules ?? {}).filter(([, entry]) => entry.receives === false);
  return kept.length === 0 ? null : Object.fromEntries(kept.map(([name]) => [name, { ...shared, receives: false }]));
}

/** The rules read from the settings by name (*shown*: a setting's value). */
export function sharedRulesOf(shown: (name: string) => unknown): SiteRuleValues {
  const numberOrNull = (name: string) => { const value = shown(name); return typeof value === "number" ? value : null; };
  return { floor_area_ratio: numberOrNull("floor_area_ratio"), site_coverage: numberOrNull("site_coverage"), height_limit: numberOrNull("height_limit") };
}
