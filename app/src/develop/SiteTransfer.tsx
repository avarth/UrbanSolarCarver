// Develop's transfer between sites (docs/massing.md): with each site on its own rules and two sites or more, what the sites short of
// FAR miss can be moved onto the extra of the others when the massing is built; while it is on, which sites receive (all by default).
// A decision of the massing, not a rule of a site: it sits in the massing step, under the floors.
import { messages } from "../messages";
import type { SiteOfDevelop } from "./SiteRules";
import { entriesOfSharedRules, rulesOfSite, type RulesScope, type SiteRulesByName, type SiteRuleValues } from "./rules_scope";

interface SiteTransferProps {
  sites: SiteOfDevelop[];
  transfer: boolean;
  /** The stored rules of each site by name, with whether it receives; null when none are stored. */
  siteRules: SiteRulesByName | null;
  scope: RulesScope;
  /** The shared FAR, coverage and height limit: what a site without its own takes. */
  shared: SiteRuleValues;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}

export function SiteTransfer({ sites, transfer, siteRules, scope, shared, disabled, onChange }: SiteTransferProps) {
  const receives = (name: string) => siteRules?.[name]?.receives ?? true;
  // A site's entry keeps its rules when whether it receives changes
  const setReceives = (name: string, value: boolean) => {
    const entries = { ...(siteRules ?? {}), [name]: { ...rulesOfSite(name, siteRules, shared), receives: value } };
    onChange({ site_rules: scope === "own" ? entries : entriesOfSharedRules(entries, shared) });
  };
  return (
    <div className="develop-transfer">
      <label className="develop-transfer-switch">
        <input type="checkbox" checked={transfer} disabled={disabled} onChange={(event) => onChange({ transfer_shortfall: event.target.checked })} />
        {messages.developTransfer}
      </label>
      {transfer && (
        <fieldset className="develop-receivers" disabled={disabled}>
          <legend>{messages.developReceivers}</legend>
          <div className="develop-receivers-list">
            {sites.map((site) => (
              <label key={site.name} className="develop-receives">
                <input type="checkbox" checked={receives(site.name)} onChange={(event) => setReceives(site.name, event.target.checked)} />
                {site.name}
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </div>
  );
}
