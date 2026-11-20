// The Develop workspace (design/develop-workspace.md): a panel over the 3D view. Its settings without headings: the rules (FAR,
// coverage, height limit, plot area: the maximum volume's footprint or a typed value), the form (height or spread in five steps,
// keep side) and the building massing's, folded; then Build massing and the massing built: three tiles (what FAR permits, what the
// envelope holds, what this form reaches), the verdict, the key of the view with its numbers (this form, the room the envelope
// leaves, what the envelope cuts from the form FAR asks), short notes, the table of storeys (folded) and the downloads. With drawn
// sites the plot area is their area, said and not asked.
import type { ReactNode } from "react";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { settingsForStep } from "../settings_form/presentation";
import { SettingGroup } from "../settings_form/SettingGroup";
import { StoreyTable, type PlatesFile } from "../steps/EnvelopeAndMassingStep";
import type { ExportDownload } from "../steps/ExportStep";
import { NumberTile } from "../common/NumberTile";
import { developReport, type Development } from "./develop_figures";
import { SiteRules, type SiteOfDevelop, type SiteRuleValues } from "./SiteRules";
import "./develop.css";

/** The setting group shown folded under its own heading (setting_presentation.json). */
const MASSING_GROUP = "Building massing";

export interface DevelopViewProps {
  form: FormState;
  onChange: (values: Record<string, unknown>) => void;
  /** Why the settings cannot be changed now (a run of the project); null when they can. */
  disabledReason: string | null;
  /** Build massing, with the reason it waits and the progress of its run. */
  buildButton: ReactNode;
  /** The massing built (plates.json); null while none is. */
  platesFile: (PlatesFile & { development?: Development }) | null;
  /** The massing was built from settings or a carving that changed since. */
  outOfDate: boolean;
  /** The massing's downloads (its mesh and its data). */
  downloads: ExportDownload[];
  onDownload: (download: ExportDownload) => void;
  /** The drawn sites while the maximum volume comes from them; null for a mesh maximum volume (the plot area is its own setting). */
  sites: SiteOfDevelop[] | null;
  terrain: boolean;
}

export function DevelopView(props: DevelopViewProps) {
  const { form, platesFile, sites } = props;
  const perSite = sites !== null && shownValue(form, "rules_per_site") === true;
  // With drawn sites the plot area is theirs; with rules per site each site's FAR, coverage and height limit are in its row
  const sharedRules = new Set(["floor_area_ratio", "site_coverage", "height_limit"]);
  const groups = settingsForStep("develop", form.mode, [], (name) => !(sites !== null && name === "plot_area") && !(perSite && sharedRules.has(name)));
  const numberOrNull = (name: string) => { const value = shownValue(form, name); return typeof value === "number" ? value : null; };
  const shared: SiteRuleValues = { floor_area_ratio: numberOrNull("floor_area_ratio"), site_coverage: numberOrNull("site_coverage"),
                                   height_limit: numberOrNull("height_limit") };
  const development = platesFile?.development;
  const fieldExtras = { plot_area: { footprintArea: development?.max_volume_footprint_m2 ?? null } };
  const groupView = (title: string) => groups.filter((group) => group.title === title).map((group) => (
    <SettingGroup key={group.title} group={group} form={form} onChange={props.onChange} disabled={props.disabledReason !== null}
                  fieldExtras={fieldExtras} untitled foldless={title === MASSING_GROUP} />
  ));
  const typedPlotArea = sites === null && typeof shownValue(form, "plot_area") === "number";
  const report = platesFile === null || development === undefined ? null
    : developReport(development, { reached: platesFile.total_floor_area_m2, typedPlotArea, terrain: props.terrain });
  return (
    <div className="develop-view" data-covers-view-left>
      <section className="develop-panel" aria-label={messages.developTitle}>
        {props.disabledReason !== null && <p className="step-reason">{props.disabledReason}</p>}
        {sites !== null && (
          <SiteRules sites={sites} perSite={perSite} shared={shared} disabled={props.disabledReason !== null} onChange={props.onChange}
                     siteRules={(shownValue(form, "site_rules") as Record<string, Partial<SiteRuleValues>> | null) ?? null} />
        )}
        {groups.filter((group) => group.title !== MASSING_GROUP).map((group) => groupView(group.title))}
        <details className="develop-massing-settings">
          <summary>{messages.developMassingSettings}</summary>
          {groupView(MASSING_GROUP)}
        </details>
        <div className="develop-build">{props.buildButton}</div>
        {platesFile === null ? <p className="develop-note">{messages.developNotBuilt}</p> : (
          <section className={props.outOfDate ? "develop-results envelope-results envelope-results-out-of-date" : "develop-results envelope-results"}>
            {props.outOfDate && <p className="out-of-date-label">{messages.outOfDateForSettings}</p>}
            {report !== null && (
              <>
                <div className={`number-tiles number-tiles-${report.tiles.length === 3 ? "three" : "two"}`}>
                  {report.tiles.map((tile) => <NumberTile key={tile.label} label={tile.label} value={tile.value} unit={tile.unit} />)}
                </div>
                {report.verdict !== null && (
                  <p className={report.verdict.short ? "develop-verdict develop-verdict-short" : "develop-verdict"}>{report.verdict.text}</p>
                )}
                <ul className="develop-key" aria-label={messages.developKeyLabel}>
                  {report.key.map((line) => (
                    <li key={line.kind} className={`develop-key-${line.kind}`}>
                      <span className="develop-key-swatch" aria-hidden="true" />{line.text}
                    </li>
                  ))}
                </ul>
                {report.sites !== null && (
                  <table className="develop-sites-table" aria-label={messages.developSitesTable}>
                    <thead>
                      <tr>{messages.developSiteResultColumns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
                    </thead>
                    <tbody>
                      {report.sites.map((row) => (
                        <tr key={row.name} className={row.short ? "develop-site-short" : undefined}>
                          <th scope="row">{row.name}</th><td>{row.permits}</td><td>{row.reached}</td><td>{row.cut}</td><td>{row.limit}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <ul className="develop-notes">{report.notes.map((note) => <li key={note}>{note}</li>)}</ul>
              </>
            )}
            {platesFile.plates.length > 0 && (
              <details className="develop-storeys">
                <summary>{messages.floorAreaPerStorey}</summary>
                <StoreyTable platesFile={platesFile} />
              </details>
            )}
            <ul className="download-list">
              {props.downloads.map((download) => (
                <li key={download.label}>
                  <button type="button" className="link-button" disabled={download.waitsForRun} onClick={() => props.onDownload(download)}>{download.label}</button>
                  {download.outOfDate && <span className="out-of-date-tag">{messages.outOfDateFile}</span>}
                </li>
              ))}
            </ul>
          </section>
        )}
      </section>
    </div>
  );
}
