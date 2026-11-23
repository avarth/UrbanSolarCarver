// Develop's rules with drawn sites (design/develop-workspace.md): a switch between all sites as one plot and each site on its own,
// and while each site is on its own, a table of each site's FAR, coverage (in percent) and height limit, each empty for no limit.
// A site without values of its own shows the shared ones; switching to each site copies them into every site, so a later change of
// a shared value does not move a site the user has set. A first row, All sites, types one value into every site at once (each site
// is still trimmed on its own area): it shows the value the sites share, or "mixed" when they differ. A site's entry also keeps
// whether it receives a transfer (SiteTransfer, in the massing step).
import { Fragment, useId } from "react";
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

/** A site's stored entry: its rules and whether it receives a transfer (absent: it does). */
export type StoredSiteRules = Partial<SiteRuleValues> & { receives?: boolean };

type RuleField = keyof SiteRuleValues;

interface SiteRulesProps {
  sites: SiteOfDevelop[];
  perSite: boolean;
  /** The stored rules of each site by name; null when none are stored. */
  siteRules: Record<string, StoredSiteRules> | null;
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
  // A site's entry keeps whether it receives when one of its rules changes
  const entry = (name: string): StoredSiteRules => ({ ...(siteRules?.[name] ?? {}), ...rulesOfSite(name, siteRules, shared) });
  const setRule = (name: string, field: RuleField, value: number | null) => {
    onChange({ site_rules: { ...(siteRules ?? {}), [name]: { ...entry(name), [field]: value } } });
  };
  const setForAll = (field: RuleField, value: number | null) => {
    const every = Object.fromEntries(sites.map((site) => [site.name, { ...entry(site.name), [field]: value }]));
    onChange({ site_rules: { ...(siteRules ?? {}), ...every } });
  };
  /** The value every site has for *field*, or undefined when they differ. */
  const common = (field: RuleField): number | null | undefined => {
    const values = new Set(sites.map((site) => rulesOfSite(site.name, siteRules, shared)[field]));
    return values.size === 1 ? [...values][0] : undefined;
  };
  const shown = (field: RuleField, value: number | null) =>
    field === "site_coverage" && value !== null ? Math.round(value * 1000) / 10 : value;
  const stored = (field: RuleField, value: number | null) => (field === "site_coverage" && value !== null ? value / 100 : value);
  const cell = (field: RuleField, value: number | null | undefined, label: string, onValue: (value: number | null) => void) => (
    <td>
      <NumberInput ariaLabel={label} value={value === undefined ? null : shown(field, value)} mayBeEmpty invalid={false} describedBy={undefined}
                   disabled={disabled} exclusiveMinimum={0} maximum={field === "site_coverage" ? 100 : undefined}
                   placeholder={value === undefined ? messages.developMixed : messages.noLimitShort}
                   onValue={(typed) => onValue(stored(field, typed))} />
    </td>
  );
  const columnName = { floor_area_ratio: messages.developSiteColumns.far, site_coverage: messages.developSiteColumns.coverage,
                       height_limit: messages.developSiteColumns.height };
  const fields: RuleField[] = ["floor_area_ratio", "site_coverage", "height_limit"];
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
            {sites.length > 1 && (
              <tr className="develop-site-rules-all">
                <th scope="row"><span className="develop-site-name">{messages.developAllSites}</span></th>
                {fields.map((field) => (
                  <Fragment key={field}>
                    {cell(field, common(field), messages.developSiteRuleLabel(messages.developAllSites, columnName[field]),
                          (value) => setForAll(field, value))}
                  </Fragment>
                ))}
              </tr>
            )}
            {sites.map((site) => {
              const rules = rulesOfSite(site.name, siteRules, shared);
              return (
                <tr key={site.name}>
                  <th scope="row">
                    <span className="develop-site-name">{site.name}</span>
                    <span className="develop-site-area">{formatNumber(site.area, messages.units.squareMetres)}</span>
                  </th>
                  {fields.map((field) => (
                    <Fragment key={field}>
                      {cell(field, rules[field], messages.developSiteRuleLabel(site.name, columnName[field]), (value) => setRule(site.name, field, value))}
                    </Fragment>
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
