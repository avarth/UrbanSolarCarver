// Develop's rules with drawn sites (docs/ui.md, Develop): a switch between one set of rules for all sites and rules per site. With one
// set, a second switch says whether it applies to the sites as a whole, as one plot, or to each site on its own, and the fields under it
// (DevelopView) hold the values. Per site, a table has each site's FAR, coverage (in percent) and height limit, each empty for no limit.
// Going to rules per site brings back the table the project last had, else it starts from the shared values.
import { useId, type MutableRefObject } from "react";
import { messages } from "../messages";
import { formatNumber } from "../format_numbers";
import { NumberInput } from "../settings_form/widgets/NumberInput";
import { entriesOfSharedRules, RULE_FIELDS, rulesOfSite, rulesScope, type RulesScope, type SiteRulesByName, type SiteRuleValues, type StoredSiteRules } from "./rules_scope";

export interface SiteOfDevelop {
  name: string;
  /** Its outline minus its holes (m2): the plot area its own rules are read against. */
  area: number;
}

type RuleField = keyof SiteRuleValues;

interface SiteRulesProps {
  sites: SiteOfDevelop[];
  scope: RulesScope;
  /** The stored rules of each site by name; null when none are stored. */
  siteRules: SiteRulesByName | null;
  /** The table of rules per site as it was when the shared rules replaced it, while Develop stays open; null without one. */
  lastTableRef: MutableRefObject<SiteRulesByName | null>;
  /** The shared FAR, coverage and height limit: what a site without its own takes. */
  shared: SiteRuleValues;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}

interface ScopeSwitchProps<Choice extends string> {
  label: string;
  choices: [Choice, string][];
  chosen: Choice;
  disabled: boolean;
  onChoose: (choice: Choice) => void;
}

function ScopeSwitch<Choice extends string>({ label, choices, chosen, disabled, onChoose }: ScopeSwitchProps<Choice>) {
  const labelId = useId();
  return (
    <div className="setting-field">
      <div className="setting-label-row"><span id={labelId} className="setting-label">{label}</span></div>
      <div className="segmented-switch setting-segmented" role="group" aria-labelledby={labelId}>
        {choices.map(([choice, name]) => (
          <button key={choice} type="button" aria-pressed={choice === chosen} disabled={disabled}
                  onClick={() => { if (choice !== chosen) onChoose(choice); }}>{name}</button>
        ))}
      </div>
    </div>
  );
}

export function SiteRules({ sites, scope, siteRules, lastTableRef, shared, disabled, onChange }: SiteRulesProps) {
  const total = sites.reduce((sum, site) => sum + site.area, 0);
  const switchTo = (next: RulesScope) => {
    if (next === "whole") {
      onChange({ rules_per_site: false });             // a table of rules per site stays stored
      return;
    }
    if (next === "each") {
      if (siteRules !== null && scope === "whole") lastTableRef.current = siteRules;
      onChange({ rules_per_site: true, site_rules: entriesOfSharedRules(siteRules, shared) });
      return;
    }
    const table = rulesScope(true, siteRules, shared) === "own" ? siteRules : lastTableRef.current ?? siteRules;
    const filled = Object.fromEntries(sites.map(({ name }) => {
      const receives = siteRules?.[name]?.receives;
      return [name, { ...rulesOfSite(name, table, shared), ...(receives === undefined ? {} : { receives }) }];
    }));
    onChange({ rules_per_site: true, site_rules: filled });
  };
  // A site's entry keeps whether it receives when one of its rules changes
  const setRule = (name: string, field: RuleField, value: number | null) => {
    const entry: StoredSiteRules = { ...(siteRules?.[name] ?? {}), ...rulesOfSite(name, siteRules, shared) };
    onChange({ site_rules: { ...(siteRules ?? {}), [name]: { ...entry, [field]: value } } });
  };
  const shown = (field: RuleField, value: number | null) =>
    field === "site_coverage" && value !== null ? Math.round(value * 1000) / 10 : value;
  const stored = (field: RuleField, value: number | null) => (field === "site_coverage" && value !== null ? value / 100 : value);
  const columnName = { floor_area_ratio: messages.developSiteColumns.far, site_coverage: messages.developSiteColumns.coverage,
                       height_limit: messages.developSiteColumns.height };
  return (
    <div className="develop-site-rules">
      {(sites.length > 1 || scope === "own") && (
        <ScopeSwitch label={messages.developRulesSetFor} disabled={disabled} chosen={scope === "own" ? "own" : "shared"}
                     choices={[["shared", messages.developRulesAllSites], ["own", messages.developRulesPerSite]]}
                     onChoose={(choice) => switchTo(choice === "own" ? "own" : "whole")} />
      )}
      {scope !== "own" && sites.length > 1 && (
        <ScopeSwitch label={messages.developRulesApplyTo} disabled={disabled} chosen={scope}
                     choices={[["whole", messages.developRulesWhole], ["each", messages.developRulesEach]]} onChoose={switchTo} />
      )}
      {scope !== "own" ? (
        <p className="develop-note">
          {(scope === "whole" ? messages.developPlotAreaFromSites : messages.developEachSiteOwnArea)(formatNumber(total, messages.units.squareMetres))}
        </p>
      ) : (
        <table className="develop-site-rules-table">
          <thead>
            <tr>
              <th scope="col">{messages.developSiteColumns.site}</th>
              {RULE_FIELDS.map((field) => <th key={field} scope="col">{columnName[field]}</th>)}
            </tr>
          </thead>
          <tbody>
            {sites.map((site) => {
              const rules = rulesOfSite(site.name, siteRules, shared);
              return (
                <tr key={site.name}>
                  <th scope="row">
                    <span className="develop-site-name">{site.name}</span>
                    <span className="develop-site-area">{formatNumber(site.area, messages.units.squareMetres)}</span>
                  </th>
                  {RULE_FIELDS.map((field) => (
                    <td key={field}>
                      <NumberInput ariaLabel={messages.developSiteRuleLabel(site.name, columnName[field])} value={shown(field, rules[field])} mayBeEmpty
                                   invalid={false} describedBy={undefined} disabled={disabled} exclusiveMinimum={0}
                                   maximum={field === "site_coverage" ? 100 : undefined} placeholder={messages.noLimitShort}
                                   onValue={(typed) => setRule(site.name, field, stored(field, typed))} />
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
