// Develop's rules with drawn sites (design/develop-workspace.md): a switch between all sites as one plot and each site on its own,
// and while each site is on its own, a table of each site's FAR, coverage (in percent) and height limit, each empty for no limit.
// A site without values of its own shows the shared ones; switching to each site copies them into every site, so a later change of
// a shared value does not move a site the user has set.
import { useId } from "react";
import { messages } from "../messages";
import { formatNumber } from "../format_numbers";
import { NumberInput } from "../settings_form/widgets/NumberInput";

export interface SiteOfDevelop {
  name: string;
  /** Its outline minus its holes (m2): the plot area its own rules are read against. */
  area: number;
}

export interface SiteRuleValues {
  floor_area_ratio: number | null;
  site_coverage: number | null;
  height_limit: number | null;
}

type RuleField = keyof SiteRuleValues;

interface SiteRulesProps {
  sites: SiteOfDevelop[];
  perSite: boolean;
  /** The stored rules of each site by name; null when none are stored. */
  siteRules: Record<string, Partial<SiteRuleValues>> | null;
  /** The shared FAR, coverage and height limit: what a site without its own takes. */
  shared: SiteRuleValues;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}

export function rulesOfSite(name: string, siteRules: SiteRulesProps["siteRules"], shared: SiteRuleValues): SiteRuleValues {
  const own = siteRules?.[name];
  return own === undefined ? shared : { floor_area_ratio: own.floor_area_ratio ?? null, site_coverage: own.site_coverage ?? null,
                                         height_limit: own.height_limit ?? null };
}

export function SiteRules({ sites, perSite, siteRules, shared, disabled, onChange }: SiteRulesProps) {
  const labelId = useId();
  const total = sites.reduce((sum, site) => sum + site.area, 0);
  const switchTo = (next: boolean) => {
    if (next === perSite) return;
    if (!next) {
      onChange({ rules_per_site: false });
      return;
    }
    // Each site starts from the shared values, kept as its own
    const filled = Object.fromEntries(sites.map((site) => [site.name, rulesOfSite(site.name, siteRules, shared)]));
    onChange({ rules_per_site: true, site_rules: { ...(siteRules ?? {}), ...filled } });
  };
  const setRule = (name: string, field: RuleField, value: number | null) => {
    const current = rulesOfSite(name, siteRules, shared);
    onChange({ site_rules: { ...(siteRules ?? {}), [name]: { ...current, [field]: value } } });
  };
  return (
    <div className="develop-site-rules">
      <div className="setting-field">
        <div className="setting-label-row"><span id={labelId} className="setting-label">{messages.developRulesFor}</span></div>
        <div className="segmented-switch setting-segmented" role="group" aria-labelledby={labelId}>
          <button type="button" aria-pressed={!perSite} disabled={disabled} onClick={() => switchTo(false)}>{messages.developRulesOnePlot}</button>
          <button type="button" aria-pressed={perSite} disabled={disabled} onClick={() => switchTo(true)}>{messages.developRulesEachSite}</button>
        </div>
      </div>
      {!perSite ? (
        <p className="develop-note">{messages.developPlotAreaFromSites(formatNumber(total, messages.units.squareMetres))}</p>
      ) : (
        <table className="develop-site-rules-table">
          <thead>
            <tr>
              <th scope="col">{messages.developSiteColumns.site}</th>
              <th scope="col">{messages.developSiteColumns.far}</th>
              <th scope="col">{messages.developSiteColumns.coverage}</th>
              <th scope="col">{messages.developSiteColumns.height}</th>
            </tr>
          </thead>
          <tbody>
            {sites.map((site) => {
              const rules = rulesOfSite(site.name, siteRules, shared);
              const coverage = rules.site_coverage === null ? null : Math.round(rules.site_coverage * 1000) / 10;
              return (
                <tr key={site.name}>
                  <th scope="row">
                    <span className="develop-site-name">{site.name}</span>
                    <span className="develop-site-area">{formatNumber(site.area, messages.units.squareMetres)}</span>
                  </th>
                  <td>
                    <NumberInput ariaLabel={messages.developSiteRuleLabel(site.name, messages.developSiteColumns.far)} value={rules.floor_area_ratio}
                                 mayBeEmpty invalid={false} describedBy={undefined} disabled={disabled} exclusiveMinimum={0}
                                 placeholder={messages.noLimitShort} onValue={(value) => setRule(site.name, "floor_area_ratio", value)} />
                  </td>
                  <td>
                    <NumberInput ariaLabel={messages.developSiteRuleLabel(site.name, messages.developSiteColumns.coverage)} value={coverage}
                                 mayBeEmpty invalid={false} describedBy={undefined} disabled={disabled} exclusiveMinimum={0} maximum={100}
                                 placeholder={messages.noLimitShort} onValue={(value) => setRule(site.name, "site_coverage", value === null ? null : value / 100)} />
                  </td>
                  <td>
                    <NumberInput ariaLabel={messages.developSiteRuleLabel(site.name, messages.developSiteColumns.height)} value={rules.height_limit}
                                 mayBeEmpty invalid={false} describedBy={undefined} disabled={disabled} exclusiveMinimum={0}
                                 placeholder={messages.noLimitShort} onValue={(value) => setRule(site.name, "height_limit", value)} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
